import numpy as np
import pytest
from fdt_biomechanics import build_tet_mesh_from_labels, check_mesh_quality, signed_volumes


def rot_z(deg):
    a = np.deg2rad(deg)
    return np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])


def test_box_counts_volume_and_conformity():
    nz, ny, nx = 6, 8, 10
    lab = np.ones((nz, ny, nx), dtype=np.uint8)
    sp = (0.5, 0.6, 1.0)
    m = build_tet_mesh_from_labels(lab, sp, (0, 0, 0), np.eye(3), [1], target_edge_mm=1.0)
    # x: 10*0.5/1 = 5 cells, y: 8*0.6/1 ~ 5 cells, z: 6 cells
    cx, cy, cz = m.info["grid_cells_zyx"][2], m.info["grid_cells_zyx"][1], m.info["grid_cells_zyx"][0]
    assert (cx, cy, cz) == (5, 5, 6)
    assert m.n_nodes == (cx + 1) * (cy + 1) * (cz + 1)
    assert m.n_tets == 6 * cx * cy * cz
    vox_vol = nx * ny * nz * sp[0] * sp[1] * sp[2]
    assert m.volumes().sum() == pytest.approx(vox_vol, rel=1e-12)
    assert (m.volumes() > 0).all()
    q = check_mesh_quality(m.nodes, m.tets)
    assert q.n_inverted == 0 and q.n_degenerate == 0
    assert q.min_scaled_jacobian > 0.1
    uniq, counts = m.face_counts()
    assert set(np.unique(counts)) <= {1, 2}
    n_boundary = 2 * 2 * (cx * cy + cy * cz + cx * cz)
    assert (counts == 1).sum() == n_boundary == len(m.boundary_faces())
    # every interior face shared by exactly two tets (conforming): total faces consistent with Euler counts
    assert (counts == 2).sum() * 2 + (counts == 1).sum() == 4 * m.n_tets


def test_boundary_faces_outward():
    lab = np.ones((3, 3, 3), dtype=np.uint8)
    m = build_tet_mesh_from_labels(lab, (1, 1, 1), (0, 0, 0), np.eye(3), [1], 1.0)
    f = m.boundary_faces()
    c = m.nodes.mean(axis=0)
    p = m.nodes[f]
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    assert (np.einsum("ij,ij->i", n, p.mean(axis=1) - c) > 0).all()


def test_geometry_mapping_anisotropic_rotated():
    lab = np.ones((4, 6, 8), dtype=np.uint8)
    sp = np.array([0.7, 0.9, 2.0])
    R = rot_z(30.0)
    origin = np.array([10.0, -20.0, 5.0])
    m = build_tet_mesh_from_labels(lab, sp, origin, R, [1], target_edge_mm=0.01)  # -> one cell per voxel
    assert m.info["grid_cells_zyx"] == [4, 6, 8]
    # corner (-0.5,-0.5,-0.5) in index space and the opposite corner
    c0 = origin + R @ (sp * (-0.5))
    c1 = origin + R @ (sp * np.array([8 - 0.5, 6 - 0.5, 4 - 0.5]))
    d0 = np.linalg.norm(m.nodes - c0, axis=1).min()
    d1 = np.linalg.norm(m.nodes - c1, axis=1).min()
    assert d0 < 1e-12 and d1 < 1e-12
    assert m.volumes().sum() == pytest.approx(4 * 6 * 8 * sp.prod(), rel=1e-12)
    assert (m.volumes() > 0).all()
    # a left-handed direction matrix still gives positive tets
    Rf = R @ np.diag([1, 1, -1.0])
    m2 = build_tet_mesh_from_labels(lab, sp, origin, Rf, [1], 0.01)
    assert (m2.volumes() > 0).all()
    assert m2.volumes().sum() == pytest.approx(m.volumes().sum(), rel=1e-12)


def test_labels_interface_and_largest_component():
    lab = np.zeros((6, 6, 12), dtype=np.uint8)
    lab[:, :, :6] = 1  # bone-like
    lab[:, :, 6:] = 2  # soft-like
    m = build_tet_mesh_from_labels(lab, (1, 1, 1), (0, 0, 0), np.eye(3), [1, 2], 1.0)
    assert set(np.unique(m.cell_label)) == {1, 2}
    iface = m.interface_nodes(1, 2)
    assert len(iface) == 7 * 7
    assert np.allclose(m.nodes[iface][:, 0], 5.5)
    assert len(m.nodes_of_label(1)) == 7 * 7 * 7
    # disconnected extra block is dropped and reported
    lab2 = np.zeros((6, 6, 20), dtype=np.uint8)
    lab2[:, :, :6] = 1
    lab2[:2, :2, 12:14] = 1
    m2 = build_tet_mesh_from_labels(lab2, (1, 1, 1), (0, 0, 0), np.eye(3), [1], 1.0)
    assert m2.info["n_dropped_cells"] == 2 * 2 * 2
    assert m2.info["n_components_found"] == 2
    assert m2.n_tets == 6 * 6 * 6 * 6


def test_missing_label_raises():
    with pytest.raises(ValueError):
        build_tet_mesh_from_labels(np.zeros((3, 3, 3), np.uint8), (1, 1, 1), (0, 0, 0), np.eye(3), [1], 1.0)


def test_inverted_element_detection():
    lab = np.ones((2, 2, 2), dtype=np.uint8)
    m = build_tet_mesh_from_labels(lab, (1, 1, 1), (0, 0, 0), np.eye(3), [1], 1.0)
    assert check_mesh_quality(m.nodes, m.tets).n_inverted == 0
    tets = m.tets.copy()
    tets[3] = tets[3][[0, 2, 1, 3]]  # flip orientation of one tet
    q = check_mesh_quality(m.nodes, tets)
    assert q.n_inverted == 1 and list(q.inverted_indices) == [3]
    assert q.min_scaled_jacobian < 0
    assert signed_volumes(m.nodes, tets)[3] < 0
    # degenerate tet (flat)
    nodes = m.nodes.copy()
    t = m.tets[0]
    nodes[t[3]] = (nodes[t[0]] + nodes[t[1]] + nodes[t[2]]) / 3
    q2 = check_mesh_quality(nodes, m.tets[:1])
    assert q2.n_degenerate == 1 and np.isinf(q2.max_aspect_ratio)


def test_regular_tet_quality():
    nodes = np.array([[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]], dtype=float)
    tets = np.array([[0, 1, 2, 3]])
    if signed_volumes(nodes, tets)[0] < 0:
        tets = tets[:, [0, 2, 1, 3]]
    q = check_mesh_quality(nodes, tets)
    assert q.min_scaled_jacobian == pytest.approx(1.0, abs=1e-12)
    assert q.max_aspect_ratio == pytest.approx(1.0, abs=1e-12)
