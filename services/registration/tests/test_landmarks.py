import numpy as np
import pytest

from fdt_registration import (RegistrationError, Transform, check_landmark_set, fiducial_registration_error, fit_landmark_transform,
                              leave_one_out_tre)

rng = np.random.default_rng(1)
F = np.array([[0, 0, 0], [60, 5, 0], [10, 70, 5], [5, 10, 80], [-40, 30, 20], [30, -35, 40], [-20, -10, 60], [45, 45, 45]], float)


def truth():
    return Transform.rigid(rotvec_deg=[12, -20, 33], t=[5, -8, 14])


def test_rigid_exact_recovery():
    T = truth()
    M = T.apply_to_points(F)
    fit = fit_landmark_transform(F, M, "rigid")
    assert fit.kind == "rigid"
    assert np.abs(fit.to_matrix() - T.to_matrix()).max() < 1e-10
    assert fiducial_registration_error(fit, F, M)["rms_mm"] < 1e-10


def test_similarity_exact_recovery():
    T = Transform.similarity(1.07, truth().linear_part(), [1, 2, 3])
    fit = fit_landmark_transform(F, T.apply_to_points(F), "similarity")
    assert fit.kind == "similarity" and np.abs(fit.to_matrix() - T.to_matrix()).max() < 1e-9


def test_affine_exact_recovery():
    T = Transform.affine(np.array([[1.1, 0.05, 0], [0, 0.9, 0.1], [0.02, 0, 1.2]]) @ truth().linear_part(), [1, 2, 3])
    fit = fit_landmark_transform(F, T.apply_to_points(F), "affine")
    assert np.abs(fit.to_matrix() - T.to_matrix()).max() < 1e-9


def test_noise_fre_and_loo_tre_are_consistent_with_noise_level():
    T = truth()
    sigma = 0.5
    M = T.apply_to_points(F) + rng.normal(0, sigma, F.shape)
    fit = fit_landmark_transform(F, M, "rigid")
    fre = fiducial_registration_error(fit, F, M)["rms_mm"]
    loo = leave_one_out_tre(F, M, "rigid")
    # isotropic noise sigma per axis: expected rms residual ~ sigma*sqrt(3) (fit absorbs 6 of 3N dof); LOO is larger than FRE
    assert 0.2 < fre < 1.6 * sigma * np.sqrt(3)
    assert loo["rms_mm"] > fre and loo["rms_mm"] < 3.0 * sigma * np.sqrt(3)
    # accuracy of the fitted transform at far-away targets stays at the noise level (8 landmarks)
    P = np.array([[0, 0, 0], [100, 100, 100], [-50, 20, 90]], float)
    assert np.linalg.norm(fit.apply_to_points(P) - T.apply_to_points(P), axis=1).max() < 1.5


def test_too_few_points():
    with pytest.raises(RegistrationError):
        fit_landmark_transform(F[:2], F[:2], "rigid")
    with pytest.raises(RegistrationError):
        fit_landmark_transform(F[:3], F[:3], "affine")


def test_clean_set_passes_check():
    chk = check_landmark_set(F, truth().apply_to_points(F) + rng.normal(0, 0.2, F.shape))
    assert chk.ok, chk.to_dict()


def test_mirrored_set_detected():
    M = truth().apply_to_points(F * np.array([-1, 1, 1]))  # left-right mirrored, then moved
    chk = check_landmark_set(F, M)
    assert "MIRRORED" in chk.flags, chk.to_dict()
    assert chk.mirrored["improper_fit_rms_mm"] < 1e-6 and chk.mirrored["proper_fit_rms_mm"] > 5
    # and nothing was silently "fixed": the proper fit is still the bad one
    assert fiducial_registration_error(fit_landmark_transform(F, M), F, M)["rms_mm"] > 5


def test_swapped_left_right_pair_detected():
    names = ["nasion", "eye_L", "eye_R", "tragion_L", "tragion_R", "pogonion", "gonion_L", "gonion_R"]
    P = np.array([[0, 90, 40], [-30, 80, 45], [30, 80, 45], [-70, 0, 30], [70, 0, 30], [0, 100, -50], [-55, 10, -35], [55, 10, -35]], float)
    M = truth().apply_to_points(P)
    swapped = M.copy()
    swapped[[3, 4]] = swapped[[4, 3]]
    chk = check_landmark_set(P, swapped, names=names)
    assert "SWAPPED_PAIRS" in chk.flags and chk.swapped_pairs[0]["pair"] == [3, 4], chk.to_dict()
    assert check_landmark_set(P, M, names=names).ok


def test_single_mislabelled_landmark_detected_as_outlier():
    M = truth().apply_to_points(F)
    M[2] += [25, -30, 15]
    chk = check_landmark_set(F, M)
    assert "OUTLIER" in chk.flags and chk.outlier_indices == [2], chk.to_dict()
