"""Computational-domain restriction (``domain_margin_mm``) and the free-dof estimator."""
import numpy as np
import pytest

from fdt_biomechanics import SolverOptions
from fdt_planning import (
    GenioplastyPlan, VolumeGeometry, compute_domain_crop, estimate_free_dofs, run_material_ensemble,
    simulate_genioplasty,
)
from fdt_planning.genioplasty import prepare_genioplasty
from phantom import BONE, SOFT, make_phantom, skin_point

PLAN = GenioplastyPlan((0, -24, -12), (0, 0, -1), (0, -5, 0), (0, 0, 0), 30)
MARGIN = 10.0  # sphere radius 40 mm: crops x, y(posterior) and z of the 104 mm phantom
NEAR = np.array([skin_point(v) for v in [(0, -1, -0.4), (0, -1, -0.55), (0.3, -1, -0.5)]])
FAR_OUT = np.array([[0.0, 0.0, 39.0], [0.0, 10.0, 38.0], [5.0, 5.0, 36.0]])  # beyond the superior z cut face (z > 28)


@pytest.fixture(scope="module")
def phantom():
    return make_phantom()


@pytest.fixture(scope="module")
def pair(phantom):
    lab, geo = phantom
    pts = np.vstack([NEAR, FAR_OUT])
    kw = dict(surface_points=pts, material_model="linear", options=SolverOptions(), target_edge_mm=4.0)
    full = simulate_genioplasty(lab, geo, BONE, SOFT, PLAN, domain_margin_mm=None, **kw)
    crop = simulate_genioplasty(lab, geo, BONE, SOFT, PLAN, domain_margin_mm=MARGIN, **kw)
    return full, crop


def test_cropped_vs_uncropped_agree_near_chin(pair):
    full, crop = pair
    assert crop.solve.converged and full.solve.converged
    n = len(NEAR)
    a, b = full.displacement_at_points[:n], crop.displacement_at_points[:n]
    err = np.linalg.norm(a - b, axis=1)
    print(f"margin {MARGIN} mm: max |du_crop - du_full| near chin = {err.max():.3f} mm "
          f"(advance 5 mm, |u| = {np.linalg.norm(a, axis=1).round(2)})")
    # Measured (4 mm staircase cells; the cropped mesh has a shifted lattice, so part of the difference is
    # discretisation, not truncation): 0.41 mm at margin 10, 0.68 mm at margin 20, 0.036 mm at margin 30.
    assert err.max() < 1.0  # < 20 % of the 5 mm advance, even for the aggressive 40 mm sphere
    assert crop.mesh.n_nodes < full.mesh.n_nodes
    assert crop.n_free_dofs < full.n_free_dofs


def test_cropped_vs_uncropped_margin_30_agrees_within_0p1mm(phantom):
    lab, geo = phantom
    kw = dict(surface_points=NEAR, material_model="linear", options=SolverOptions(), target_edge_mm=4.0)
    full = simulate_genioplasty(lab, geo, BONE, SOFT, PLAN, domain_margin_mm=None, **kw)
    crop = simulate_genioplasty(lab, geo, BONE, SOFT, PLAN, domain_margin_mm=30.0, **kw)
    err = np.linalg.norm(full.displacement_at_points - crop.displacement_at_points, axis=1)
    print(f"margin 30 mm: max near-chin difference {err.max():.4f} mm")
    assert err.max() < 0.1


def test_far_points_outside_domain_are_exactly_zero_and_counted(pair):
    _full, crop = pair
    far = crop.displacement_at_points[len(NEAR):]
    assert np.all(far == 0.0)
    assert crop.n_points_outside_domain == len(FAR_OUT)
    assert not crop.inside_mask[len(NEAR):].any()
    assert crop.inside_mask[:len(NEAR)].all()
    assert any("Computational domain truncated" in w and "artificial boundary" in w for w in crop.warnings)
    assert any("outside the truncated computational domain" in w for w in crop.warnings)
    d = crop.to_dict()["domain"]
    assert d["margin_mm"] == MARGIN and d["n_artificially_fixed_nodes"] > 0 and d["cut_faces"]
    assert d["index_box_xyz"]["lo"] and d["cropped_shape_zyx"] != d["original_shape_zyx"]
    assert crop.to_dict()["n_points_outside_domain"] == len(FAR_OUT)


def test_no_truncation_no_warning_and_identical(phantom):
    lab, geo = phantom
    kw = dict(surface_points=NEAR, material_model="linear", options=SolverOptions(), target_edge_mm=5.0)
    a = simulate_genioplasty(lab, geo, BONE, SOFT, PLAN, domain_margin_mm=None, **kw)
    b = simulate_genioplasty(lab, geo, BONE, SOFT, PLAN, domain_margin_mm=500.0, **kw)
    np.testing.assert_array_equal(a.displacement_at_points, b.displacement_at_points)
    assert not any("truncated" in w for w in b.warnings)
    assert b.to_dict()["domain"]["n_artificially_fixed_nodes"] == 0


def test_artificial_nodes_are_fixed_on_cut_faces(phantom):
    lab, geo = phantom
    prob = prepare_genioplasty(lab, geo, BONE, SOFT, PLAN, 4.0, MARGIN)
    art = prob.artificial_nodes
    assert len(art) > 0
    for n in art:
        assert np.all(prob.dirichlet[int(n)] == 0.0)
    assert estimate_free_dofs(prob) == 3 * (prob.mesh.n_nodes - len(prob.dirichlet))
    # all artificial nodes lie on the box faces: world z of the cut faces
    full_prob = prepare_genioplasty(lab, geo, BONE, SOFT, PLAN, 4.0, None)
    assert estimate_free_dofs(full_prob) > estimate_free_dofs(prob)
    assert len(full_prob.artificial_nodes) == 0


def _rot(deg_z, deg_x):
    cz, sz = np.cos(np.radians(deg_z)), np.sin(np.radians(deg_z))
    cx, sx = np.cos(np.radians(deg_x)), np.sin(np.radians(deg_x))
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    return Rz @ Rx


def test_crop_with_rotated_direction_maps_nodes_to_same_world_positions():
    n, sp = 40, 1.5
    D = _rot(25.0, 15.0)
    origin = np.array([10.0, -20.0, 30.0])
    gz, gy, gx = np.meshgrid(*[np.arange(n)] * 3, indexing="ij")
    idx = np.stack([gx, gy, gz], -1).astype(float)  # (z,y,x,3 as xyz index)
    ctr = np.array([n / 2 - 0.5] * 3)
    lab = np.zeros((n, n, n), np.uint8)
    lab[np.linalg.norm(idx - ctr, axis=-1) <= 17] = SOFT
    block = (np.abs(idx[..., 0] - ctr[0]) <= 7) & (np.abs(idx[..., 1] - ctr[1]) <= 7) & (idx[..., 2] >= 12) & (idx[..., 2] <= 26)
    lab[block] = BONE
    geo = VolumeGeometry((sp,) * 3, tuple(origin), D)
    plane_idx = np.array([ctr[0], ctr[1], 17.0])
    plane_pt = origin + D @ (plane_idx * sp)
    normal = D @ np.array([0.0, 0.0, -1.0])  # towards the lower part of the block in index space
    plan = GenioplastyPlan(tuple(plane_pt), tuple(normal), (0, 0, 1.0), (0, 0, 0), 9.0)
    margin = 6.0
    crop = compute_domain_crop(lab.shape, geo, plan, margin)
    lo, hi = crop["lo_xyz"], crop["hi_xyz"]
    assert crop["cut_faces"] and np.all(hi - lo < n)
    # cell == voxel (edge = spacing), so cropped and uncropped meshes live on the same lattice
    full = prepare_genioplasty(lab, geo, BONE, SOFT, plan, sp, None).mesh
    cropped = prepare_genioplasty(lab, geo, BONE, SOFT, plan, sp, margin).mesh
    Dinv = np.linalg.inv(D)
    idx_full = (Dinv @ (full.nodes - origin).T).T / sp
    inbox = np.all((idx_full >= lo - 0.5 - 1e-6) & (idx_full <= hi - 0.5 + 1e-6), axis=1)
    a = np.round(full.nodes[inbox], 6)
    b = np.round(cropped.nodes, 6)
    key = lambda x: x[np.lexsort(x.T[::-1])]
    assert a.shape == b.shape
    np.testing.assert_allclose(key(a), key(b), atol=1e-5)


def test_ensemble_accepts_domain_margin_progress_and_problem(phantom):
    lab, geo = phantom
    calls = []
    e = run_material_ensemble(lab, geo, BONE, SOFT, PLAN, NEAR, n_samples=2, seed=3, model="linear",
                              options=SolverOptions(), target_edge_mm=5.0, domain_margin_mm=MARGIN,
                              progress=lambda i, n: calls.append((i, n)))
    assert calls == [(0, 2), (1, 2)] and e.converged.all()
    prob = prepare_genioplasty(lab, geo, BONE, SOFT, PLAN, 5.0, MARGIN)
    e2 = run_material_ensemble(lab, geo, BONE, SOFT, PLAN, NEAR, n_samples=2, seed=3, model="linear",
                               options=SolverOptions(), problem=prob)
    np.testing.assert_array_equal(e.std_magnitude, e2.std_magnitude)
    with pytest.raises(RuntimeError, match="stop"):
        def boom(i, n):
            raise RuntimeError("stop")
        run_material_ensemble(lab, geo, BONE, SOFT, PLAN, NEAR, n_samples=2, model="linear", problem=prob,
                              progress=boom)


def test_plane_far_from_bone_gives_clear_error(phantom):
    lab, geo = phantom
    far = GenioplastyPlan((0, 0, -50), (0, 0, -1), (0, -5, 0), (0, 0, 0), 1.0)
    # sphere radius 1 + 5 mm around z=-50 in the phantom contains soft tissue but no bone
    with pytest.raises(ValueError, match="far from the bone"):
        prepare_genioplasty(lab, geo, BONE, SOFT, far, 4.0, 5.0)
