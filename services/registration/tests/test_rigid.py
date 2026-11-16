import numpy as np
import pytest

from fdt_registration import apply_transform, fit_landmarks, register_surfaces, validate_rigid

POINTS = np.array([[0, 0, 0], [10, 0, 0], [0, 20, 0], [1, 2, 15], [-3, 7, 4]], float)


def pose():
    angle = np.deg2rad(17)
    c, s = np.cos(angle), np.sin(angle)
    m = np.eye(4)
    m[:3, :3] = [[c, -s, 0], [s, c, 0], [0, 0, 1]]
    m[:3, 3] = [8, -12, 4]
    return m


def test_landmarks_recover_rotation_translation_and_independent_tre():
    matrix = pose()
    held_out = [[2, 3, 4], [-7, 1, 20]]
    result = fit_landmarks(POINTS, apply_transform(POINTS, matrix),
                           validation_moving=held_out, validation_fixed=apply_transform(held_out, matrix))
    np.testing.assert_allclose(result.matrix, matrix, atol=1e-10)
    assert result.metrics["fre"]["rms_mm"] < 1e-10
    assert result.metrics["validation_tre"]["rms_mm"] < 1e-10
    assert result.to_dict()["data_status"] == "ESTIMATED"


def test_fre_is_never_used_as_tre():
    result = fit_landmarks(POINTS, POINTS)
    assert result.metrics["validation_tre"] is None
    with pytest.raises(ValueError, match="independent"):
        fit_landmarks(POINTS, POINTS, validation_moving=POINTS[:1], validation_fixed=POINTS[:1])


@pytest.mark.parametrize("moving,fixed", [
    ([[0, 0, 0]] * 3, [[0, 0, 0]] * 3),
    ([[0, 0, 0], [1, 1, 1], [2, 2, 2]], [[0, 0, 0], [1, 1, 1], [2, 2, 2]]),
    (POINTS, POINTS[:3]),
    (POINTS * np.nan, POINTS),
])
def test_bad_landmarks_fail(moving, fixed):
    with pytest.raises(ValueError):
        fit_landmarks(moving, fixed)


def test_scaling_is_not_silently_fitted():
    with pytest.raises(ValueError, match="FRE"):
        fit_landmarks(POINTS, 3 * POINTS, max_rms_mm=0.1)


@pytest.mark.parametrize("matrix", [np.diag([2, 1, 1, 1]), np.diag([-1, 1, 1, 1]), np.zeros((4, 4))])
def test_nonrigid_transforms_rejected(matrix):
    with pytest.raises(ValueError):
        validate_rigid(matrix)


def test_surface_icp_recovers_known_motion_from_close_initial_pose():
    rng = np.random.default_rng(42)
    moving = rng.normal(size=(500, 3)) * [8, 13, 21]
    matrix = pose()
    initial = matrix.copy()
    initial[:3, 3] += [0.5, -0.8, 0.4]
    result = register_surfaces(moving, apply_transform(moving, matrix), initial=initial, max_rms_mm=0.05)
    np.testing.assert_allclose(result.matrix, matrix, atol=1e-6)
    assert result.metrics["overlap_fraction"] == 1.0
    assert result.metrics["validation_tre"] is None


def test_icp_rejects_no_overlap_and_honours_cancellation():
    initial = np.eye(4)
    initial[:3, 3] = 1000
    with pytest.raises(ValueError, match="overlap"):
        register_surfaces(POINTS, POINTS, initial=initial, max_correspondence_mm=1)

    def cancel():
        raise InterruptedError("cancelled")
    with pytest.raises(InterruptedError):
        register_surfaces(POINTS, POINTS, check_cancel=cancel)


def test_icp_iteration_exhaustion_is_not_success():
    rng = np.random.default_rng(7)
    a = rng.normal(size=(300, 3)) * 10
    initial = pose()
    initial[:3, 3] += [2, -3, 1]
    with pytest.raises(ValueError, match="did not converge"):
        register_surfaces(a, apply_transform(a, pose()), initial=initial, max_iterations=1)
