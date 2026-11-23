"""Regression tests for the mesh-topology QC, hollow-structure volume and thin-structure fixes.

1. meshops.edge_manifold_stats sorted over the wrong axis (every mesh looked open / non-manifold).
2. subvoxel.to_world emitted INWARD faces; meshops.orient_outward made every component positive (cavity shells
   were added to the volume instead of subtracted): nesting-aware orientation.
3. subvoxel.label_surfaces collapsed thin plates (margin floor for thin runs)."""
import numpy as np
import pytest
import trimesh
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation as R
from skimage import measure

from fdt_ingestion import ingest_paths
from fdt_ingestion.synthetic import Geometry, write_nifti
from fdt_reconstruction import ReconstructionConfig, reconstruct
from fdt_reconstruction import meshops as mo
from fdt_reconstruction import subvoxel as sub
from fdt_reconstruction import surface as surf

DIRECTIONS = {
    "identity": np.eye(3),
    "rotated": R.from_euler("xyz", [20, 35, 50], degrees=True).as_matrix(),
    "det_neg": np.diag([-1.0, 1.0, 1.0]),
    "permuted": np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0.0]]),
    "permuted_odd": np.array([[0, 1, 0], [1, 0, 0], [0, 0, 1.0]]),
    "rotated_det_neg": R.from_euler("xyz", [20, 35, 50], degrees=True).as_matrix() @ np.diag([1.0, 1.0, -1.0]),
}


def _radius_grid(n, spacing=(1.0, 1.0, 1.0)):
    c = (n - 1) / 2.0
    z, y, x = np.mgrid[:n, :n, :n]
    return np.sqrt(((x - c) * spacing[0]) ** 2 + ((y - c) * spacing[1]) ** 2 + ((z - c) * spacing[2]) ** 2)


# ------------------------------------------------------------------------------------------------ bug 1
def test_edge_manifold_stats_closed_open_nonmanifold():
    ico = trimesh.creation.icosphere(subdivisions=2)
    v, f = np.asarray(ico.vertices), np.asarray(ico.faces, dtype=np.int64)
    assert mo.edge_manifold_stats(f) == (True, True)
    assert mo.edge_manifold_stats(f[1:]) == (False, True)  # one face missing: open but manifold
    extra = np.concatenate([f, [[f[0, 0], f[0, 1], len(v)]]])  # third face on an existing edge
    assert mo.edge_manifold_stats(extra) == (False, False)


def test_hygiene_reports_closed_manifold_for_marching_cubes_mesh():
    ball = (_radius_grid(40) <= 12).astype(np.uint8)
    v, f = sub.label_surfaces(ball, [1], (1, 1, 1), [0, 0, 0], np.eye(3))[1]
    _v, _f, rep = mo.hygiene(v, f)
    assert rep["closed"] is True and rep["edge_manifold"] is True


# ------------------------------------------------------------------------------------------------ bug 2 (a)
@pytest.mark.parametrize("name", list(DIRECTIONS))
def test_to_world_is_outward_for_every_direction(name):
    D = DIRECTIONS[name]
    sp = (0.7, 0.9, 1.3)  # x, y, z
    n = 40
    z, y, x = np.mgrid[:n, :n, :n]
    g = (10 - np.sqrt((x - 20.3) ** 2 + (y - 19.7) ** 2 + (z - 20.1) ** 2)).astype(np.float32)
    v, f, _n, _val = measure.marching_cubes(g, 0.0, spacing=(sp[2], sp[1], sp[0]))
    w, ff = sub.to_world(v, f, None, [1.0, 2.0, 3.0], D)
    vol = surf.signed_volume(w, ff)
    assert vol > 0
    assert vol == pytest.approx(4 / 3 * np.pi * 10 ** 3 * np.prod(sp), rel=0.02)


@pytest.mark.parametrize("name", ["identity", "rotated", "det_neg", "permuted_odd"])
def test_ball_and_shell_need_zero_flips(name):
    D = DIRECTIONS[name]
    r = _radius_grid(56)
    ball = (r <= 20).astype(np.uint8)
    shell = ((r <= 22) & (r >= 11)).astype(np.uint8)
    for lab in (ball, shell):
        v, f = sub.label_surfaces(lab, [1], (1, 1, 1), [0, 0, 0], D)[1]
        _v, _f, rep = mo.hygiene(v, f)
        assert rep["components_flipped_outward"] == 0
        assert rep["closed"] and rep["edge_manifold"] and rep["n_open_components"] == 0
    # the hollow shell has exactly one cavity shell
    assert rep["n_cavity_shells"] == 1 and rep["n_components"] == 2


# ------------------------------------------------------------------------------------------------ bug 2 (b, c)
@pytest.mark.parametrize("name", ["identity", "det_neg", "rotated"])
def test_hollow_shell_volume_matches_legacy_accuracy(name, tmp_path):
    D = DIRECTIONS[name]
    n, sp = 72, (1.0, 1.0, 1.0)
    r = _radius_grid(n)
    shell = ((r <= 30) & (r >= 15)).astype(np.uint8)
    exact = 4 / 3 * np.pi * (30 ** 3 - 15 ** 3)  # 98 960 mm3
    vl, fl = surf.extract_surface(shell, sp, [0, 0, 0], D)
    err_legacy = surf.signed_volume(vl, fl) / exact - 1
    v, f = sub.label_surfaces(shell, [1], sp, [0, 0, 0], D)[1]
    v2, f2, rep = mo.hygiene(v, f)
    err_sub = surf.signed_volume(v2, f2) / exact - 1
    print(f"\nshell {name}: legacy error {100 * err_legacy:+.3f} %, sub-voxel + hygiene {100 * err_sub:+.3f} %")
    assert abs(err_legacy) < 0.01 and abs(err_sub) < 0.01  # was +28.7 % (outer + cavity)
    assert abs(err_sub) < abs(err_legacy) + 0.005
    st = surf.write_glb(v2, f2, tmp_path / "shell.glb")  # GeometryStats.volume_mm3 = signed volume of what was written
    assert st.watertight and st.volume_mm3 == pytest.approx(exact, rel=0.01)


def _nested_spheres():
    parts = []
    off = 0
    for rad in (30.0, 20.0, 10.0):  # outer solid, cavity, island inside the cavity
        m = trimesh.creation.icosphere(subdivisions=3, radius=rad)
        parts.append((np.asarray(m.vertices, float), np.asarray(m.faces, np.int64) + off))
        off += len(m.vertices)
    return np.concatenate([p[0] for p in parts]), [p[1] for p in parts]


def test_orient_nested_depths_and_sign_recovery():
    v, fs = _nested_spheres()

    def vols(f):
        out = []
        for fk in fs_split(f):
            a, b, c = v[fk[:, 0]], v[fk[:, 1]], v[fk[:, 2]]
            out.append(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)
        return np.array(out)

    n0, n1 = len(fs[0]), len(fs[1])

    def fs_split(f):
        return [f[:n0], f[n0:n0 + n1], f[n0 + n1:]]

    expect = np.sign([1, -1, 1])
    rng = np.random.default_rng(0)
    for trial in range(6):
        flips = rng.integers(0, 2, 3).astype(bool)
        parts = [fk[:, ::-1] if fl else fk for fk, fl in zip(fs, flips)]
        f = np.concatenate(parts)
        f2, rep = mo.orient_nested(v, f)
        assert np.array_equal(np.sign(vols(f2)), expect)
        assert rep["n_cavity_shells"] == 1 and rep["n_open_components"] == 0
        # a component is flipped only if its sign disagreed
        wanted_flips = int(((np.sign(vols(f)) != expect)).sum())
        assert rep["components_flipped_outward"] == wanted_flips
    total = vols(f2).sum()
    assert total == pytest.approx(4 / 3 * np.pi * (30 ** 3 - 20 ** 3 + 10 ** 3), rel=0.03)


def test_orient_nested_open_component_untouched_and_disjoint_solids_positive():
    a = trimesh.creation.icosphere(subdivisions=2, radius=5)
    b = trimesh.creation.icosphere(subdivisions=2, radius=5)
    bv = np.asarray(b.vertices) + [30.0, 0, 0]
    v = np.concatenate([a.vertices, bv])
    fa = np.asarray(a.faces)[:, ::-1]  # inward -> must be flipped
    fb_open = (np.asarray(b.faces) + len(a.vertices))[2:][:, ::-1]  # open + inward: left alone
    f = np.concatenate([fa, fb_open])
    f2, rep = mo.orient_nested(v, f)
    assert rep == {"components_flipped_outward": 1, "n_cavity_shells": 0, "n_open_components": 1}
    assert np.array_equal(f2[len(fa):], fb_open)
    assert surf.signed_volume(v, f2[:len(fa)]) > 0


def test_orient_outward_wrapper_and_winding_number():
    m = trimesh.creation.icosphere(subdivisions=2, radius=10)
    v, f = np.asarray(m.vertices), np.asarray(m.faces)[:, ::-1]
    f2, nflip = mo.orient_outward(v, f)
    assert nflip == 1 and surf.signed_volume(v, f2) > 0
    w = mo.winding_number(np.array([[0, 0, 0], [30, 0, 0.0]]), v, f2)
    assert w[0] == pytest.approx(1.0, abs=1e-6) and w[1] == pytest.approx(0.0, abs=1e-6)
    w_in = mo.winding_number(np.array([[0, 0, 0.0]]), v, f)
    assert w_in[0] == pytest.approx(-1.0, abs=1e-6)


# ------------------------------------------------------------------------------------------------ bug 3
def _axis_hits(v, f, ax, pu, pv):
    """Sorted coordinates along axis ``ax`` where the axis-parallel line through (pu, pv) crosses the mesh."""
    us = [a for a in range(3) if a != ax]
    A, B, C = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    p = np.array([pu, pv])
    a2, b2, c2 = A[:, us] - p, B[:, us] - p, C[:, us] - p

    def cr(x, y):
        return x[:, 0] * y[:, 1] - x[:, 1] * y[:, 0]

    d0, d1, d2 = cr(b2, c2), cr(c2, a2), cr(a2, b2)
    inside = ((d0 >= 0) & (d1 >= 0) & (d2 >= 0)) | ((d0 <= 0) & (d1 <= 0) & (d2 <= 0))
    tot = d0 + d1 + d2
    ok = inside & (np.abs(tot) > 1e-14)
    return np.sort((d0[ok] * A[ok, ax] + d1[ok] * B[ok, ax] + d2[ok] * C[ok, ax]) / tot[ok])


def _plate(t, normal_xyz, inplane=64, margin=10):
    shape_xyz = [inplane] * 3
    shape_xyz[normal_xyz] = t + 2 * margin
    arr = np.zeros(shape_xyz[::-1], np.uint8)
    sl = [slice(None)] * 3
    sl[2 - normal_xyz] = slice(margin, margin + t)
    arr[tuple(sl)] = 1
    return arr


def _central_thickness(arr, normal_xyz, spacing, **kw):
    """Median thickness (in voxels along the plate normal) of the plate mesh over a 7x7 grid of lines in the CENTRE
    of the plate (rim excluded); fails if a line does not cross exactly two faces."""
    v, f = sub.label_surfaces(arr, [1], spacing, [0, 0, 0], np.eye(3), **kw)[1]
    shape_xyz = arr.shape[::-1]
    c = [(s - 1) / 2 * sp for s, sp in zip(shape_xyz, spacing)]
    us = [a for a in range(3) if a != normal_xyz]
    th = []
    for a in np.linspace(-8, 8, 7):
        for b in np.linspace(-8, 8, 7):
            h = _axis_hits(v, f, normal_xyz, c[us[0]] + a * spacing[us[0]] + 0.0137,
                           c[us[1]] + b * spacing[us[1]] + 0.0071)
            assert len(h) == 2, f"line crosses {len(h)} faces"
            th.append(h[1] - h[0])
    return float(np.median(th)) / spacing[normal_xyz]


@pytest.mark.parametrize("spacing,normal_xyz", [((1, 1, 1), 2), ((1, 1, 1), 0), ((0.5, 0.5, 1.5), 2),
                                                ((0.5, 0.5, 1.5), 0), ((1.5, 0.5, 0.5), 0)])
@pytest.mark.parametrize("t,tol", [(1, 0.05), (2, 0.05), (3, 0.05), (5, 0.05)])
def test_thin_plate_thickness_is_binary_thickness(spacing, normal_xyz, t, tol):
    th = _central_thickness(_plate(t, normal_xyz), normal_xyz, spacing)
    print(f"\nplate {t} vox spacing={spacing} normal={'xyz'[normal_xyz]}: {th:.3f} voxel")
    assert th == pytest.approx(float(t), rel=tol / t if t == 1 else tol)


def test_one_voxel_plate_collapsed_without_the_floor():
    """Documents the bug the floor fixes: thin_run_vox=0 reproduces the legacy collapse (0.004 voxel)."""
    assert _central_thickness(_plate(1, 2), 2, (1, 1, 1), thin_run_vox=0) < 0.05


def test_one_voxel_background_gap_stays_open():
    n = 64
    arr = np.zeros((30, n, n), np.uint8)
    arr[5:12, :, :] = 1
    arr[13:20, :, :] = 2
    out = sub.label_surfaces(arr, [1, 2], (1, 1, 1), [0, 0, 0], np.eye(3))
    c = (n - 1) / 2
    zs = {}
    for lab, (v, f) in out.items():
        h = _axis_hits(v, f, 2, c + 0.0137, c + 0.0071)
        assert len(h) == 2
        zs[lab] = h
    gap = zs[2][0] - zs[1][1]
    assert gap == pytest.approx(1.0, abs=0.05)  # two separate surfaces, 1 voxel apart
    assert zs[1][1] - zs[1][0] == pytest.approx(7.0, abs=0.05) and zs[2][1] - zs[2][0] == pytest.approx(7.0, abs=0.05)


def test_thin_floor_leaves_non_thin_nodes_bit_for_bit_unchanged():
    rng = np.random.default_rng(3)
    lab = np.zeros((40, 40, 40), np.uint8)
    lab[5:35, 5:35, 5:35] = 1  # thick body
    lab[15:25, 15:25, 15:17] = 2  # 2-voxel plate inside it
    lab[8:12, 8:12, 30:33] = 3
    lab[rng.random(lab.shape) < 0.02] = 0
    pad = 5
    Lp = np.pad(lab, pad)
    # random winner/competitor values: only the identity of the untouched nodes matters here
    own = rng.random(Lp.shape).astype(np.float32)
    others = (own * 0.7).astype(np.float32)
    new_own, thin = sub._thin_run_floor(Lp, own, others, 3)
    assert thin.any() and (~thin).any()
    assert np.array_equal(new_own[~thin], own[~thin])  # bit-for-bit
    assert (new_own >= own).all() and (new_own != own).any()


def test_thick_structure_fields_unchanged_by_floor():
    """Surfaces of a thick body are identical (to float precision) with and without the thin-run floor."""
    r = _radius_grid(50)
    ball = (r <= 18).astype(np.uint8)
    v0, f0 = sub.label_surfaces(ball, [1], (1, 1, 1), [0, 0, 0], np.eye(3), thin_run_vox=0)[1]
    v1, f1 = sub.label_surfaces(ball, [1], (1, 1, 1), [0, 0, 0], np.eye(3))[1]
    vol0, vol1 = surf.signed_volume(v0, f0), surf.signed_volume(v1, f1)
    exact = 4 / 3 * np.pi * 18 ** 3
    print(f"\nsphere R=18: volume error before {100 * (vol0 / exact - 1):+.4f} %, after {100 * (vol1 / exact - 1):+.4f} %")
    assert abs(vol1 - vol0) / vol0 < 5e-4


def test_sphere_volume_error_unchanged():
    r = _radius_grid(56)
    ball = (r <= 20).astype(np.uint8)
    exact = 4 / 3 * np.pi * 20 ** 3
    errs = []
    for T in (0, 3):
        v, f = sub.label_surfaces(ball, [1], (1, 1, 1), [0, 0, 0], np.eye(3), thin_run_vox=T)[1]
        errs.append(surf.signed_volume(v, f) / exact - 1)
    assert abs(errs[1] - errs[0]) < 5e-4 and abs(errs[1]) < 0.01


@pytest.mark.parametrize("T", [0, 3])
def test_touching_labels_stay_coincident_with_a_thin_plate(T):
    n = 48
    arr = np.zeros((26, n, n), np.uint8)
    arr[5:13, :, :] = 2  # thick slab
    arr[13:15, :, :] = 1  # 2-voxel plate resting on it
    out = sub.label_surfaces(arr, [1, 2], (1, 1, 1), [0, 0, 0], np.eye(3), thin_run_vox=T)
    va, vb = out[1][0], out[2][0]
    c = (n - 1) / 2
    band = (np.abs(va[:, 0] - c) < 10) & (np.abs(va[:, 1] - c) < 10) & (va[:, 2] > 12) & (va[:, 2] < 13)
    assert band.sum() > 50
    d, _ = cKDTree(vb).query(va[band])
    assert d.max() < 1e-4  # the interface vertices of both labels are the same points


def test_thin_voxel_fractions_and_info_out():
    arr = _plate(1, 2)
    info = {}
    sub.label_surfaces(arr, [1], (1, 1, 1), [0, 0, 0], np.eye(3), info_out=info)
    assert info[1]["thin_voxel_fraction"] == 1.0 and info[1]["thin_run_vox"] == 3
    assert sub.thin_voxel_fractions(arr, [1], 3)[1]["thin_voxel_fraction"] == 1.0
    ball = (_radius_grid(60) <= 25).astype(np.uint8)
    assert sub.thin_voxel_fractions(ball, [1], 3)[1]["thin_voxel_fraction"] < 0.01


# ------------------------------------------------------------------------------------------------ pipeline wiring
def _label_volume_with_plate(tmp_path):
    lab = np.zeros((30, 40, 40), np.uint8)
    lab[5:25, 5:35, 5:35] = 1
    lab[27:28, 5:35, 5:35] = 2  # 1-voxel plate
    geom = Geometry(spacing=(1.0, 1.0, 1.0), origin=(0.0, 0.0, 0.0))
    write_nifti(lab, geom, tmp_path / "x_label.nii.gz")
    return tmp_path / "x_label.nii.gz"


@pytest.mark.parametrize("method", ["subvoxel", "binary"])
def test_pipeline_warns_about_thin_structures(tmp_path, method):
    path = _label_volume_with_plate(tmp_path)
    r = ingest_paths([path], tmp_path / "work")
    layers, issues = reconstruct(r, tmp_path / "out", ReconstructionConfig(surface_method=method))
    warn = [i for i in issues if i.code == "THIN_STRUCTURE_PARTIAL_VOLUME"]
    names = {l.id: l.name for l in layers}
    assert [names[i.layer_id] for i in warn] == ["Label 2"]
    plate = [l for l in layers if l.name == "Label 2"][0]
    thin = plate.provenance[0].params["thin_structure"]
    assert thin["thin_voxel_fraction"] == 1.0 and thin["protected_by_margin_floor"] == (method == "subvoxel")
    thick = [l for l in layers if l.name == "Label 1"][0]
    assert thick.provenance[0].params["thin_structure"]["thin_voxel_fraction"] < 0.01
    if method == "subvoxel":
        assert plate.geometry_stats.volume_mm3 == pytest.approx(30.0 * 30.0 * 1.0, rel=0.1)
