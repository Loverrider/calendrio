import numpy as np
import pytest
import trimesh

from fdt_validation import (
    average_symmetric_surface_distance, dice, hausdorff, hd95, interval_coverage, jaccard, landmark_errors,
    percentile_report, regional_surface_error, surface_distances, target_registration_error, volume_difference,
)


def sphere_mask(shape, center, r, spacing=(1, 1, 1)):
    z, y, x = np.indices(shape)
    sx, sy, sz = spacing
    d2 = ((x - center[0]) * sx) ** 2 + ((y - center[1]) * sy) ** 2 + ((z - center[2]) * sz) ** 2
    return d2 <= r * r


def test_dice_jaccard_basic():
    a = np.zeros((10, 10, 10), bool); a[2:6, 2:6, 2:6] = True
    assert dice(a, a) == 1.0 and jaccard(a, a) == 1.0
    b = np.zeros_like(a); b[7:9, 7:9, 7:9] = True
    assert dice(a, b) == 0.0 and jaccard(a, b) == 0.0
    c = np.zeros_like(a); c[2:6, 2:6, 4:8] = True  # overlap 4x4x2 = 32 of 64 each
    assert dice(a, c) == pytest.approx(2 * 32 / 128)
    assert jaccard(a, c) == pytest.approx(32 / 96)
    with pytest.raises(ValueError):
        dice(a, a[:5])


def test_empty_mask_edge_cases():
    e = np.zeros((6, 6, 6), bool)
    a = e.copy(); a[2:4, 2:4, 2:4] = True
    assert dice(e, e) == 1.0 and jaccard(e, e) == 1.0
    assert dice(e, a) == 0.0 and jaccard(a, e) == 0.0
    assert hd95(e, e) == 0.0 and hausdorff(e, e) == 0.0 and average_symmetric_surface_distance(e, e) == 0.0
    assert np.isinf(hd95(e, a)) and np.isinf(hausdorff(a, e)) and np.isinf(average_symmetric_surface_distance(a, e))


def test_identical_masks_zero_distance():
    a = sphere_mask((30, 30, 30), (15, 15, 15), 8)
    assert hd95(a, a, (1, 1, 1)) == 0.0 and hausdorff(a, a) == 0.0 and average_symmetric_surface_distance(a, a) == 0.0


def test_two_spheres_hd_equals_radius_gap():
    d = 3.0
    shape = (80, 80, 80)
    a = sphere_mask(shape, (40, 40, 40), 15)
    b = sphere_mask(shape, (40, 40, 40), 15 + d)
    hd, h95, assd = hausdorff(a, b), hd95(a, b), average_symmetric_surface_distance(a, b)
    print("spheres iso: HD", hd, "HD95", h95, "ASSD", assd)
    tol = 1.0  # one voxel: surface-voxel discretisation
    assert abs(hd - d) <= tol and abs(h95 - d) <= tol and abs(assd - d) <= tol


def test_two_spheres_anisotropic_spacing():
    d = 4.0
    sp = (0.5, 0.5, 2.0)  # x,y,z mm
    shape = (40, 100, 100)  # z,y,x
    c = (50, 50, 20)
    ra, rb = 12.0, 12.0 + d
    a = sphere_mask(shape, c, ra, sp)
    b = sphere_mask(shape, c, rb, sp)
    hd = hausdorff(a, b, sp)
    assert abs(hd - d) <= 2.0  # worst voxel dimension is 2 mm (z)
    assert hd95(a, b, sp) == pytest.approx(d, abs=2.0)


def test_shifted_masks_distance():
    a = np.zeros((20, 20, 40), bool); a[5:15, 5:15, 5:20] = True
    b = np.zeros_like(a); b[5:15, 5:15, 10:25] = True  # shifted by 5 voxels along x
    sp = (0.8, 1.0, 1.0)
    # surface voxels of the two slabs: the farthest pair is across the shift: 5 voxels * 0.8 mm
    assert hausdorff(a, b, sp) == pytest.approx(5 * 0.8, abs=1.0)
    assert dice(a, b) == pytest.approx(2 * 10 * 10 * 10 / (2 * 1500))
    assert hausdorff(a, b, sp) == hausdorff(b, a, sp)


def test_volume_difference():
    a = np.zeros((10, 10, 10), bool); a[:5] = True
    b = np.zeros_like(a); b[:4] = True
    v = volume_difference(a, b, (2.0, 1.0, 1.0))
    assert v.volume_a_mm3 == 1000.0 * 1.0 and v.volume_b_mm3 == 800.0
    assert v.signed_diff_mm3 == 200.0 and v.relative_diff == pytest.approx(0.25)
    assert volume_difference(a, np.zeros_like(a), (1, 1, 1)).relative_diff is None


def test_surface_distances_concentric_spheres_and_shift():
    A = trimesh.creation.icosphere(subdivisions=4, radius=10.0)
    B = trimesh.creation.icosphere(subdivisions=4, radius=12.0)
    r = surface_distances(A.vertices, A.faces, B.vertices, B.faces)
    print("concentric spheres: a->b mean", r.a_to_b.mean, "b->a mean", r.b_to_a.mean, "res", r.sampling_resolution_mm)
    tol = 2 * r.sampling_resolution_mm + 0.02  # tessellation sag + sampling gap
    assert r.a_to_b.mean == pytest.approx(2.0, abs=tol) and r.b_to_a.mean == pytest.approx(2.0, abs=tol)
    assert r.hausdorff == pytest.approx(2.0, abs=tol)
    assert r.a_to_b.rms >= r.a_to_b.mean - 1e-12 and r.a_to_b.p95 <= r.a_to_b.max
    # translated copy: mean distance about 0 along axis? check hausdorff <= shift
    C = A.copy(); C.apply_translation([1.0, 0, 0])
    r2 = surface_distances(A.vertices, A.faces, C.vertices, C.faces)
    assert 0.0 < r2.hausdorff <= 1.0 + tol
    # identical
    r0 = surface_distances(A.vertices, A.faces, A.vertices, A.faces)
    assert r0.a_to_b.max < tol and r0.symmetric_mean < tol
    assert len(r.vertex_distances_a) == len(A.vertices)
    import json; json.dumps(r.to_dict())


def test_regional_surface_error():
    err = np.array([1.0, 2.0, 3.0, 10.0, 20.0, 30.0])
    reg = np.array([1, 1, 1, 2, 2, 2])
    out = regional_surface_error(err, reg, {1: "chin", 2: "cheek"})
    assert out[1]["mean"] == pytest.approx(2.0) and out[2]["max"] == 30.0
    assert out[1]["name"] == "chin" and out[2]["worst_indices"][0] == 5
    with pytest.raises(ValueError):
        regional_surface_error(err, reg[:3])


def test_percentile_report():
    e = np.arange(1, 101, dtype=float)
    r = percentile_report(e, worst_k=3)
    assert r.n == 100 and r.mean == pytest.approx(50.5) and r.median == pytest.approx(50.5)
    assert r.p95 == pytest.approx(np.percentile(e, 95)) and r.max == 100.0
    assert r.worst_indices == [99, 98, 97] and r.worst_values == [100.0, 99.0, 98.0]
    empty = percentile_report([])
    assert empty.n == 0 and np.isnan(empty.mean) and empty.to_dict()["mean"] is None and empty.worst_indices == []
    with pytest.raises(ValueError):
        percentile_report([1.0, np.nan])
    assert percentile_report([5.0], worst_k=10).worst_indices == [0]


def test_tre_and_landmarks():
    p = np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0.0]])
    T = np.eye(4); T[:3, 3] = [1, 0, 0]
    q = p - [1, 0, 0]
    t = target_registration_error(p, q, T)
    assert np.allclose(t.errors, 0) and t.mean == 0 and t.n == 3
    t2 = target_registration_error(p, p + [3, 4, 0])
    assert np.allclose(t2.errors, 5.0) and t2.rms == pytest.approx(5.0)
    with pytest.raises(ValueError):
        target_registration_error(p, p[:2])
    pred = {"a": (0, 0, 0), "b": (0, 3, 4), "c": (1, 1, 1), "extra": (9, 9, 9)}
    truth = {"a": (0, 0, 0), "b": (0, 0, 0), "c": (1, 1, 2), "missing": (0, 0, 0)}
    rep = landmark_errors(pred, truth)
    assert rep.per_landmark == {"a": 0.0, "b": 5.0, "c": 1.0}
    assert rep.mean == pytest.approx(2.0) and rep.worst_name == "b" and rep.worst_error == 5.0
    assert rep.p95 == pytest.approx(np.percentile([0, 5, 1], 95))
    assert rep.missing_in_pred == ["missing"] and rep.missing_in_truth == ["extra"]
    none = landmark_errors({}, {"a": (0, 0, 0)})
    assert none.n == 0 and none.worst_name is None


def test_interval_coverage():
    rng = np.random.default_rng(0)
    truth = rng.standard_normal(20000)
    lo, hi = np.full(20000, -1.6449), np.full(20000, 1.6449)  # nominal 90% interval of N(0,1)
    c = interval_coverage(truth, lo, hi)
    assert c.coverage == pytest.approx(0.90, abs=0.01)
    assert c.n_below + c.n_above + c.n_inside == c.n and c.mean_width == pytest.approx(2 * 1.6449)
    c2 = interval_coverage([0.0, 5.0, -5.0], [-1, -1, -1], [1, 1, 1])
    assert (c2.n_inside, c2.n_above, c2.n_below) == (1, 1, 1) and c2.coverage == pytest.approx(1 / 3)
    assert interval_coverage([1.0], [1.0], [1.0]).coverage == 1.0  # inclusive bounds
    with pytest.raises(ValueError):
        interval_coverage([0.0], [1.0], [0.0])
    with pytest.raises(ValueError):
        interval_coverage([0.0, 1.0], [0.0], [1.0])
    assert np.isnan(interval_coverage([], [], []).coverage)
