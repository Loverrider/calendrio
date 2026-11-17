import numpy as np
import pytest
from scipy.ndimage import binary_dilation, gaussian_filter

from fdt_registration import (GridSpec, QCThresholds, RegistrationBlockedError, RegistrationError, Transform, Volume,
                              absolute_difference, apply_checked, assess_registration, checkerboard, fuse, jacobian_volume,
                              register_intensity, resample_checked, resample_volume)
from regutil import measure, smooth_field


def folding_field(grid):
    c = grid.coordinates()
    r = c - grid.centre()
    g = np.exp(-(r**2).sum(-1) / (2 * 20.0**2))
    u = np.zeros(c.shape)
    u[..., 0] = -1.6 * r[..., 0] * g  # d u_x / d x = -1.6 at the centre -> det = 1 - 1.6 < 0
    return u.astype(np.float32)


def test_folding_field_is_blocked(textured):
    F, lab = textured
    T = Transform.from_field(folding_field(F.grid), F.grid)
    rep = assess_registration(T, F, F)
    measure("folding_fraction_nonpositive", rep.sections["jacobian"]["fraction_nonpositive"])
    assert rep.verdict == "BLOCK" and "FOLDING" in rep.reason_codes
    assert rep.sections["jacobian"]["min"] < 0 and rep.blocked


def test_smooth_deformation_has_no_folding_and_is_accepted_without_bone(textured):
    F, lab = textured
    T = Transform.from_field(smooth_field(F.grid, 6.0), F.grid)
    rep = assess_registration(T, F, F)
    assert rep.sections["jacobian"]["fraction_nonpositive"] == 0 and rep.sections["jacobian"]["min"] > 0.5
    assert "FOLDING" not in rep.reason_codes and rep.sections["jacobian"]["bending_energy_mean_mm-2"] > 0


def test_deformation_stretching_bone_is_blocked_and_soft_only_is_not(textured):
    F, lab = textured
    grid = F.grid
    bone = (lab >= 2).astype(np.uint8)
    r = grid.coordinates() - grid.centre()
    stretch = np.zeros(r.shape)
    stretch[..., 0] = 0.10 * r[..., 0]  # 10 % stretch along x everywhere: det 1.1, no folding, but bone is stretched
    T = Transform.from_field(stretch.astype(np.float32), grid)
    rep = assess_registration(T, F, F, bone_mask=bone, rigid_anatomy=True)
    measure("bone_stretch_fraction_outside(10% stretch)", rep.sections["bone_stretch"]["fraction_outside"])
    assert rep.verdict == "BLOCK" and "BONE_DEFORMED" in rep.reason_codes
    assert rep.sections["bone_stretch"]["fraction_outside"] > 0.9
    # same smooth deformation but with the displacement switched off inside (dilated) bone, smoothly: near-rigid bone
    keep = gaussian_filter(binary_dilation(bone > 0, iterations=3).astype(float), 1.0)
    soft = (smooth_field(grid, 8.0) * (1 - keep)[..., None]).astype(np.float32)
    rep2 = assess_registration(Transform.from_field(soft, grid), F, F, bone_mask=bone, rigid_anatomy=True)
    measure("bone_stretch_fraction_outside(soft-only deformation)", rep2.sections["bone_stretch"]["fraction_outside"])
    assert "BONE_DEFORMED" not in rep2.reason_codes and rep2.sections["bone_stretch"]["fraction_outside"] < 0.10


def test_rigid_anatomy_scaling_rules(phantom):
    F, lab = phantom
    ok = Transform.rigid(rotvec_deg=[2, 1, 3], t=[3, 2, 1])
    assert "SCALING_ON_RIGID_ANATOMY" not in assess_registration(ok, F, F, rigid_anatomy=True).reason_codes
    sc = Transform.similarity(1.05, np.eye(3), [0, 0, 0])
    rep = assess_registration(sc, F, F, rigid_anatomy=True)
    assert rep.verdict == "BLOCK" and "SCALING_ON_RIGID_ANATOMY" in rep.reason_codes
    assert assess_registration(sc, F, F, rigid_anatomy=True, allow_scaling=True).verdict != "BLOCK"
    shear = Transform.affine(np.array([[1, 0.05, 0], [0, 1, 0], [0, 0, 1.0]]), [0, 0, 0])
    assert "SCALING_ON_RIGID_ANATOMY" in assess_registration(shear, F, F, rigid_anatomy=True).reason_codes
    just_in = Transform.similarity(1.015, np.eye(3), [0, 0, 0])  # inside 1 +- 0.02 (but beyond half tolerance -> REVIEW)
    r = assess_registration(just_in, F, F, rigid_anatomy=True)
    assert r.verdict == "REVIEW" and "SCALING_ON_RIGID_ANATOMY_MARGINAL" in r.reason_codes
    mirror = Transform.affine(np.diag([-1.0, 1, 1]), [0, 0, 0])
    assert "REFLECTION_OR_SINGULAR" in assess_registration(mirror, F, F).reason_codes


def test_implausible_global_motion_and_no_overlap(phantom):
    F, _ = phantom
    rot = Transform.rigid(rotvec_deg=[0, 0, 100], t=[0, 0, 0])
    assert "IMPLAUSIBLE_ROTATION" in assess_registration(rot, F, F).reason_codes
    assert "LARGE_ROTATION" in assess_registration(Transform.rigid(rotvec_deg=[0, 0, 40]), F, F).reason_codes
    far = Transform.rigid(rotvec_deg=[0, 0, 0], t=[600, 0, 0])
    rep = assess_registration(far, F, F)
    assert rep.verdict == "BLOCK" and "NO_OVERLAP" in rep.reason_codes
    huge = Transform.similarity(2.5, np.eye(3), [0, 0, 0])
    assert "IMPLAUSIBLE_SCALE" in assess_registration(huge, F, F).reason_codes


def test_unrelated_volumes_are_not_accepted(phantom):
    F, _ = phantom
    rng = np.random.default_rng(5)
    U = gaussian_filter(rng.normal(size=F.array.shape), 3)
    U = Volume(((U - U.min()) * 100).astype(np.float32), F.spacing, F.origin, F.direction)
    res = register_intensity(F, U, mode="rigid", metric="mattes_mi", init="geometry")
    rep = assess_registration(res.transform, F, U, result=res)
    measure("unrelated_volumes_verdict / nmi_gain", f"{rep.verdict} / {rep.sections['similarity']['nmi_gain_over_null']:.4f}")
    assert rep.verdict != "ACCEPT" and "NO_SIMILARITY_GAIN" in rep.reason_codes
    # and a different phantom (other head size/noise seed) with unrelated structure inside
    assert rep.sections["similarity"]["nmi_gain_over_null"] < 0.02


def test_identity_self_registration_is_accepted(phantom):
    F, lab = phantom
    rep = assess_registration(Transform.identity(), F, F, bone_mask=(lab >= 2), rigid_anatomy=True)
    assert rep.verdict == "ACCEPT", rep.reasons
    assert rep.sections["foreground_dice"]["after"] == pytest.approx(1.0)


def test_landmark_tre_in_report(phantom):
    F, _ = phantom
    T = Transform.rigid(rotvec_deg=[3, 2, 1], t=[2, 1, 0])
    pts = np.random.default_rng(0).uniform(-40, 40, (6, 3))
    rep = assess_registration(T, landmarks=(pts, T.apply_to_points(pts)))
    assert rep.sections["landmarks"]["tre_mean_mm"] < 1e-9 and rep.verdict == "ACCEPT"
    bad = assess_registration(T, landmarks=(pts, T.apply_to_points(pts) + [8, 0, 0]))
    assert bad.verdict == "BLOCK" and "TRE_HIGH" in bad.reason_codes
    mid = assess_registration(T, landmarks=(pts, T.apply_to_points(pts) + [3, 0, 0]))
    assert mid.verdict == "REVIEW"


def test_surface_check_in_report():
    import trimesh

    m = trimesh.creation.icosphere(subdivisions=3, radius=40)
    fv, ff = m.vertices, m.faces
    T = Transform.rigid(rotvec_deg=[0, 0, 0], t=[0, 0, 0])
    ok = assess_registration(T, surfaces=(fv, ff, fv, ff))
    assert ok.verdict == "ACCEPT"
    off = assess_registration(T, surfaces=(fv, ff, fv * 1.2, ff))
    assert off.verdict == "BLOCK" and "SURFACE_RESIDUAL_HIGH" in off.reason_codes


def test_gate_refuses_blocked_unless_override_recorded(textured):
    F, lab = textured
    T = Transform.from_field(folding_field(F.grid), F.grid)
    rep = assess_registration(T, F, F)
    assert rep.blocked
    with pytest.raises(RegistrationBlockedError) as ei:
        apply_checked(T, rep)
    assert ei.value.report is rep and "FOLDING" in str(ei.value)
    with pytest.raises(RegistrationBlockedError):
        fuse(F, F, T, rep)
    with pytest.raises(RegistrationBlockedError):
        resample_checked(F, F.grid, T, rep)
    for bad in ("", "  ", "ok", None):
        with pytest.raises(RegistrationBlockedError):
            apply_checked(T, rep, override_reason=bad)
    out = apply_checked(T, rep, override_reason="reviewed by Dr X: folding is in air outside the head")
    assert out.provenance["qc"]["verdict"] == "BLOCK" and "Dr X" in out.provenance["qc"]["override_reason"]
    fr = fuse(F, F, T, rep, override_reason="synthetic test of the override path", mode="difference")
    assert fr.provenance["qc"]["override_reason"] and fr.fused.array.shape == F.array.shape
    # a report from another transform cannot be used to bypass the gate
    with pytest.raises(RegistrationError):
        apply_checked(Transform.identity(), rep)


def test_review_and_accept_pass_the_gate_and_record_verdict(phantom):
    F, _ = phantom
    T = Transform.rigid(rotvec_deg=[1, 1, 1], t=[2, 0, 0])
    rep = assess_registration(T, F, resample_volume(F, F.grid, T.inverse(), default_value=-1000), rigid_anatomy=True)
    assert rep.verdict == "ACCEPT", rep.reasons
    for mode in ("checkerboard", "blend", "difference", "moved"):
        fr = fuse(F, resample_volume(F, F.grid, T.inverse(), default_value=-1000), T, rep, mode=mode)
        assert fr.provenance["qc"]["verdict"] == "ACCEPT" and fr.provenance["qc"]["override_reason"] is None


def test_visualisation_arrays_have_geometry(phantom):
    F, _ = phantom
    cb = checkerboard(F, Volume(F.array * 0.5 + 100, F.spacing, F.origin, F.direction), tiles=4)
    assert cb.grid.same_as(F.grid) and cb.array.shape == F.array.shape
    assert np.unique(cb.array[::10, ::12, ::10]).size > 2
    diff = absolute_difference(F, F)
    assert diff.array.max() == 0
    T = Transform.from_field(smooth_field(F.grid, 6.0), F.grid)
    J = jacobian_volume(T, F.grid)
    assert J.grid.same_as(F.grid) and 0.5 < J.array.min() and J.array.max() < 1.5
    assert np.allclose(jacobian_volume(Transform.rigid(rotvec_deg=[3, 2, 1], t=[1, 2, 3]), F.grid).array, 1.0, atol=1e-5)
