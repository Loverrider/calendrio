import numpy as np
import pytest
import SimpleITK as sitk

from fdt_registration import (GridSpec, NonLinearTransformError, Transform, make_provenance, resample_volume,
                              transform_landmarks)
from regutil import smooth_field

rng = np.random.default_rng(0)
PTS = rng.uniform(-50, 50, (20, 3))


def test_rigid_convention_and_inverse_exact():
    T = Transform.rigid(rotvec_deg=[10, 20, 30], t=[1, 2, 3])
    np.testing.assert_allclose(T.apply_to_points(PTS), PTS @ T.linear_part().T + [1, 2, 3])
    back = T.apply_to_points(T.apply_to_points(PTS), direction="moving_to_fixed")
    assert np.abs(back - PTS).max() < 1e-12
    inv = T.inverse()
    assert inv.kind == "rigid" and np.abs(inv.to_matrix() @ T.to_matrix() - np.eye(4)).max() < 1e-12
    assert inv.provenance["inverse_error_mm"]["max"] < 1e-12


def test_compose_matches_sequential_application_and_kind():
    R = Transform.rigid(rotvec_deg=[5, -7, 9], t=[3, 0, -2])
    S = Transform.similarity(1.1, Transform.rigid(rotvec_deg=[0, 0, 20]).linear_part(), [0, 1, 0])
    c = S.compose(R)  # S(R(x))
    assert c.kind == "similarity"
    np.testing.assert_allclose(c.apply_to_points(PTS), S.apply_to_points(R.apply_to_points(PTS)), atol=1e-10)
    np.testing.assert_allclose(c.to_matrix(), S.to_matrix() @ R.to_matrix())
    assert np.abs(c.inverse().compose(c).to_matrix() - np.eye(4)).max() < 1e-12


def test_kind_validation():
    with pytest.raises(ValueError):
        Transform.rigid(R=np.diag([1.1, 1, 1]))
    with pytest.raises(ValueError):
        Transform.from_matrix(np.diag([2.0, 1, 1, 1]), kind="rigid")
    assert Transform.from_matrix(np.diag([2.0, 2, 2, 1])).kind == "similarity"
    assert Transform.from_matrix(np.diag([2.0, 1, 1, 1])).kind == "affine"


def test_json_roundtrip_all_kinds(tmp_path):
    grid = GridSpec((12, 14, 10), (2, 2, 3), (5, -4, 1))
    D = Transform.from_field(smooth_field(grid, 3.0), grid, provenance=make_provenance("test", {"a": 1}, ["abc"]))
    A = Transform.affine(np.diag([1.1, 0.9, 1.0]), [1, 2, 3])
    for T in (A, D, Transform.chain(D, A)):
        T2 = Transform.from_json(T.to_json())
        assert T2.kind == T.kind
        np.testing.assert_allclose(T2.apply_to_points(PTS / 5 + 10), T.apply_to_points(PTS / 5 + 10), atol=1e-6)
        p = T.save(tmp_path / "t.json")
        np.testing.assert_allclose(Transform.load(p).apply_to_points(PTS / 5 + 10), T.apply_to_points(PTS / 5 + 10), atol=1e-6)
    assert D.provenance["inputs_sha256"] == ["abc"] and D.provenance["engine_version"]
    assert Transform.from_json(D.to_json()).provenance["method"] == "test"


@pytest.mark.parametrize("ext", ["tfm", "h5"])
def test_itk_roundtrip_linear_composite_and_field(tmp_path, ext):
    grid = GridSpec((12, 14, 10), (2, 2, 3), (5, -4, 1))
    A = Transform.affine(np.diag([1.1, 0.9, 1.0]), [1, 2, 3])
    D = Transform.from_field(smooth_field(grid, 3.0), grid)
    q = grid.index_to_physical(rng.uniform(1, 8, (10, 3)))
    for T in (A, Transform.chain(D, A)):  # D first, then A (checks the ITK composite order mapping)
        if T.kind == "displacement" and ext == "tfm":
            continue
        T.save(tmp_path / f"t.{ext}")
        L = Transform.load(tmp_path / f"t.{ext}")
        np.testing.assert_allclose(L.apply_to_points(q), T.apply_to_points(q), atol=1e-4)
    assert Transform.load(tmp_path / f"t.{ext}").provenance["inputs_sha256"]


def test_to_sitk_composite_order_matches_application_order():
    grid = GridSpec((12, 14, 10), (2, 2, 3), (5, -4, 1))
    D = Transform.from_field(smooth_field(grid, 3.0), grid)
    A = Transform.rigid(rotvec_deg=[0, 0, 30], t=[4, 0, 0])
    T = Transform.chain(D, A)
    q = grid.index_to_physical(np.array([4.0, 5.0, 6.0]))
    np.testing.assert_allclose(T.to_sitk().TransformPoint(tuple(q)), T.apply_to_points(q), atol=1e-6)
    assert not np.allclose(Transform.chain(A, D).apply_to_points(q), T.apply_to_points(q), atol=1e-3)


def test_deformable_inverse_reports_numerical_error():
    grid = GridSpec((24, 24, 24), (3, 3, 3), (0, 0, 0))
    D = Transform.from_field(smooth_field(grid, 6.0), grid)
    inv = D.inverse()
    err = inv.provenance["inverse_error_mm"]
    assert 0 <= err["max"] < 0.15 and err["n_points"] > 0  # smooth 6 mm field on a 3 mm grid
    y = grid.index_to_physical(rng.uniform(4, 19, (50, 3)))
    assert D.inverse_residual_mm(y) < 1e-3
    np.testing.assert_allclose(D.apply_to_points(y, direction="moving_to_fixed"), inv.apply_to_points(y), atol=0.15)


def test_to_matrix_refuses_deformable():
    grid = GridSpec((8, 8, 8), (3, 3, 3), (0, 0, 0))
    with pytest.raises(NonLinearTransformError):
        Transform.from_field(smooth_field(grid, 1.0), grid).to_matrix()


def test_resample_with_transform_convention(phantom):
    F, _ = phantom
    T = Transform.rigid(rotvec_deg=[0, 0, 0], t=[8.0, 0, 0])  # x_moving = x_fixed + 8 mm in x
    M = resample_volume(F, F.grid, T, default_value=-1000)
    # value at fixed voxel x equals F at x + 8 mm = 2 voxels further along +x
    np.testing.assert_allclose(M.array[:, :, 10:30], F.array[:, :, 12:32], atol=1e-3)


def test_transform_landmarks_default_direction_is_moving_to_fixed():
    T = Transform.rigid(rotvec_deg=[0, 0, 90], t=[10, 0, 0])
    lm = {"a": np.array([1.0, 2, 3])}
    fixed_pt = np.array([5.0, -3, 2])
    moving_pt = T.apply_to_points(fixed_pt)
    np.testing.assert_allclose(transform_landmarks({"a": moving_pt}, T)["a"], fixed_pt, atol=1e-12)


def test_workflow_convention_conversion_both_ways():
    """API/workflow matrices are moving->fixed; Transform is fixed->moving. They are exact inverses."""
    from fdt_registration import apply_transform

    M_mf = Transform.rigid(rotvec_deg=[3, -7, 20], t=[8.0, -12.0, 4.0]).to_matrix()  # p_fixed = R p_moving + t
    T = Transform.from_moving_to_fixed_matrix(M_mf)
    p_moving = np.array([[10.0, 5.0, -3.0], [0.0, 0.0, 0.0]])
    p_fixed = apply_transform(p_moving, M_mf)  # workflow layer
    np.testing.assert_allclose(T.apply_to_points(p_moving, direction="moving_to_fixed"), p_fixed, atol=1e-10)
    np.testing.assert_allclose(T.apply_to_points(p_fixed), p_moving, atol=1e-10)  # fixed -> moving
    np.testing.assert_allclose(T.to_moving_to_fixed_matrix(), M_mf, atol=1e-12)
    assert T.kind == "rigid"
