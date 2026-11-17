import numpy as np
import pytest

from fdt_ingestion.synthetic import make_head_phantom, rotation_direction
from fdt_registration import (Transform, Volume, assess_registration, register_bspline, register_intensity, resample_volume)
from regutil import measure, probe_points, smooth_field, tre_at

VOXEL = 4.0


def moved_copy(F: Volume, T_fixed_to_moving: Transform, fill=-1000.0) -> Volume:
    """A moving image M with M(T x) = F(x): sample F through T^-1 on the (same) grid."""
    return resample_volume(F, F.grid, T_fixed_to_moving.inverse(), default_value=fill)


def test_rigid_recovery_monomodal(phantom):
    F, _ = phantom
    T = Transform.rigid(rotvec_deg=[6, -4, 8], t=[7, -5, 4])  # fixed -> moving
    M = moved_copy(F, T)
    res = register_intensity(F, M, mode="rigid", metric="mean_squares", init="identity")
    err = tre_at(res.transform, T, probe_points(F.grid))
    measure("rigid_mse_tre_max_mm(voxel=4)", round(float(err.max()), 3))
    assert err.max() < 0.5 * VOXEL and res.transform.kind == "rigid"
    assert res.transform.provenance["params"]["seed"] == 12345 and res.iterations > 0


def test_rigid_registration_is_deterministic(phantom):
    F, _ = phantom
    M = moved_copy(F, Transform.rigid(rotvec_deg=[3, 2, -5], t=[4, 3, -2]))
    a = register_intensity(F, M, mode="rigid", metric="mattes_mi", init="geometry", seed=7)
    b = register_intensity(F, M, mode="rigid", metric="mattes_mi", init="geometry", seed=7)
    # same seed + same thread count: identical sample points; ITK's threaded reductions may differ in the last bits (observed
    # < 1e-9), so compare at 1e-6 mm/unit instead of bitwise
    np.testing.assert_allclose(a.transform.to_matrix(), b.transform.to_matrix(), atol=1e-6)
    c = register_intensity(F, M, mode="rigid", metric="mattes_mi", init="geometry", seed=8)
    assert c.transform.provenance["params"]["seed"] == 8


def test_multimodal_mutual_information_rigid(phantom):
    F, _ = phantom
    T = Transform.rigid(rotvec_deg=[5, -4, 6], t=[6, -4, 4])
    a = moved_copy(F, T).array.astype(float)
    remap = np.where(a < -500, 0.0, np.where(a < 500, 300 + a * 0.5, 100 + (1200 - a) * 0.2))  # non-monotonic ("MR-like")
    M = Volume((remap + np.random.default_rng(3).normal(0, 15, a.shape)).astype(np.float32), F.spacing, F.origin, F.direction)
    res = register_intensity(F, M, mode="rigid", metric="mattes_mi", init="geometry")
    err = tre_at(res.transform, T, probe_points(F.grid))
    measure("rigid_mi_multimodal_tre_max_mm(voxel=4)", round(float(err.max()), 3))
    assert err.max() < 0.5 * VOXEL
    # mean squares must NOT be trusted on this pair (documents why MI is needed): the MI result is better
    bad = register_intensity(F, M, mode="rigid", metric="mean_squares", init="geometry")
    assert tre_at(bad.transform, T, probe_points(F.grid)).max() > err.max()
    rep = assess_registration(res.transform, F, M, result=res, initial=Transform.identity())
    assert rep.verdict == "ACCEPT", rep.reasons
    assert rep.sections["similarity"]["nmi_gain_over_null"] > 0.1


def test_affine_recovery(phantom):
    F, _ = phantom
    A = np.array([[1.06, 0.03, 0], [0, 0.97, 0.02], [0.01, 0, 1.04]]) @ Transform.rigid(rotvec_deg=[4, -3, 5]).linear_part()
    T = Transform.affine(A, [6, -4, 3])
    res = register_intensity(F, moved_copy(F, T), mode="affine", metric="mean_squares", init="identity")
    err = tre_at(res.transform, T, probe_points(F.grid))
    measure("affine_mse_tre_max_mm(voxel=4)", round(float(err.max()), 3))
    assert err.max() < 0.5 * VOXEL
    np.testing.assert_allclose(res.transform.singular_values(), T.singular_values(), atol=0.02)


def test_similarity_recovery(phantom):
    F, _ = phantom
    T = Transform.similarity(1.05, Transform.rigid(rotvec_deg=[3, -2, 6]).linear_part(), [5, -3, 4])
    res = register_intensity(F, moved_copy(F, T), mode="similarity", metric="correlation", init="identity")
    err = tre_at(res.transform, T, probe_points(F.grid))
    measure("similarity_corr_tre_max_mm(voxel=4)", round(float(err.max()), 3))
    assert err.max() < 0.5 * VOXEL and res.transform.kind == "similarity"


def test_anisotropic_rotated_direction_volumes():
    vol, lab, g = make_head_phantom(shape_zyx=(40, 48, 40), spacing=(3.0, 3.0, 3.0), anisotropic=True, seed=2)  # z spacing 6 mm
    D = rotation_direction(deg_about_z=20, deg_about_x=-10)
    centre = np.asarray(g.origin) + g.direction @ (np.array([(vol.shape[2] - 1) * g.spacing[0], (vol.shape[1] - 1) * g.spacing[1],
                                                           (vol.shape[0] - 1) * g.spacing[2]]) / 2)
    half = D @ (np.array([(vol.shape[2] - 1) * g.spacing[0], (vol.shape[1] - 1) * g.spacing[1], (vol.shape[0] - 1) * g.spacing[2]]) / 2)
    F = Volume(vol.astype(np.float32), g.spacing, centre - half, D)  # same content, oblique axes
    assert F.spacing[2] == 6.0
    T = Transform.rigid(rotvec_deg=[5, -4, 7], t=[6, -5, 5])
    M = moved_copy(F, T)
    res = register_intensity(F, M, mode="rigid", metric="mean_squares", init="identity")
    err = tre_at(res.transform, T, probe_points(F.grid))
    measure("rigid_aniso_oblique_tre_max_mm(vox 3x3x6)", round(float(err.max()), 3))
    assert err.max() < 0.5 * 6.0 and err.max() < 3.0  # < half of the largest voxel edge (and < 1 voxel in-plane)


def test_init_from_supplied_transform_and_landmarks(phantom):
    F, _ = phantom
    T = Transform.rigid(rotvec_deg=[8, -6, 40], t=[10, -6, 5])  # 40 deg about z: far for a gradient method from identity
    M = moved_copy(F, T)
    pts = probe_points(F.grid)
    near = Transform.rigid(rotvec_deg=[8, -6, 34], t=[8, -4, 4])
    r1 = register_intensity(F, M, mode="rigid", metric="mean_squares", init="transform", initial_transform=near)
    assert tre_at(r1.transform, T, pts).max() < 0.5 * VOXEL
    lm_f = pts
    lm_m = T.apply_to_points(pts) + np.random.default_rng(0).normal(0, 1.0, pts.shape)
    r2 = register_intensity(F, M, mode="rigid", metric="mean_squares", init="landmarks", landmarks=(lm_f, lm_m))
    assert tre_at(r2.transform, T, pts).max() < 0.5 * VOXEL
    assert r2.transform.provenance["params"]["init"] == "landmarks"


def test_multistart_escapes_local_optimum(phantom):
    F, _ = phantom
    T = Transform.rigid(rotvec_deg=[0, 0, 100], t=[0, 0, 0])
    M = moved_copy(F, T)
    pts = probe_points(F.grid)
    ms = register_intensity(F, M, mode="rigid", metric="mean_squares", init="identity", multi_start=True, start_angles_deg=(90.0,))
    e_ms = tre_at(ms.transform, T, pts).max()
    single = register_intensity(F, M, mode="rigid", metric="mean_squares", init="identity", multi_start=False)
    e_single = tre_at(single.transform, T, pts).max()
    measure("multistart_100deg_tre_max_mm / single_start", f"{e_ms:.3f} / {e_single:.3f}")
    assert ms.n_starts == 7 and len(ms.start_metrics) == 7  # bounded: identity + 6
    assert e_ms < 0.5 * VOXEL and e_ms <= e_single + 1e-9


def test_masks_are_used(phantom):
    F, lab = phantom
    T = Transform.rigid(rotvec_deg=[4, -3, 5], t=[5, -3, 3])
    M = moved_copy(F, T)
    # corrupt a region of the moving image; a fixed mask excluding the corrupted region (mapped back) recovers the truth
    M2 = Volume(M.array.copy(), M.spacing, M.origin, M.direction)
    M2.array[:, :14, :] = 500.0
    pts = probe_points(F.grid)
    mask = Volume((lab > 0).astype(np.uint8), F.spacing, F.origin, F.direction)
    mask.array[:, :20, :] = 0
    r = register_intensity(F, M2, mode="rigid", metric="mean_squares", init="identity", fixed_mask=mask)
    assert tre_at(r.transform, T, pts).max() < 0.5 * VOXEL
    assert r.transform.provenance["params"]["masks"] == [True, False]


def test_bspline_recovers_known_smooth_deformation(textured):
    F, lab = textured
    grid = F.grid
    Td = Transform.from_field(smooth_field(grid, 10.0), grid)  # fixed -> moving, up to ~10 mm = 2 voxels (5 mm)
    M = resample_volume(F, grid, Td.inverse(), default_value=-1000)
    aff = register_intensity(F, M, mode="affine", metric="mean_squares", init="identity")
    bs = register_bspline(F, M, initial=aff.transform, metric="mean_squares", mesh_sizes=(2, 4), iterations=60, sampling_fraction=0.3)
    pts = grid.coordinates()[lab > 0]
    e_aff = np.linalg.norm(aff.transform.apply_to_points(pts) - Td.apply_to_points(pts), axis=1)
    e_bs = np.linalg.norm(bs.transform.apply_to_points(pts) - Td.apply_to_points(pts), axis=1)
    measure("bspline_mean_err_mm(voxel=5) affine-only / bspline", f"{e_aff.mean():.3f} / {e_bs.mean():.3f} (max {e_bs.max():.3f})")
    assert e_bs.mean() < 1.0 * 5.0  # < 1 voxel
    assert e_bs.mean() < e_aff.mean()  # the deformable step helps
    rep = assess_registration(bs.transform, F, M, result=bs, initial=aff.transform)
    assert rep.sections["jacobian"]["fraction_nonpositive"] == 0.0, rep.sections["jacobian"]
    assert rep.verdict in ("ACCEPT", "REVIEW") and not rep.blocked
    assert bs.transform.is_deformable and bs.transform.provenance["method"] == "intensity_bspline"
    # dense conversion
    dense = bs.transform.to_displacement_field(grid)
    assert dense.array.shape == tuple(grid.shape) + (3,)
