import numpy as np
import pytest

from fdt_ingestion.synthetic import make_head_phantom


@pytest.fixture(scope="session")
def phantom():
    return make_head_phantom(shape_zyx=(48, 56, 48), spacing=(3.0, 3.0, 3.0), seed=1)


@pytest.fixture(scope="session")
def phantom_aniso():
    return make_head_phantom(shape_zyx=(48, 56, 48), spacing=(3.0, 3.0, 3.0), anisotropic=True, seed=2)


def codes(result, severity=None):
    return [i.code for i in result.issues if severity is None or i.severity.value == severity]


def world_of_voxels(spacing, origin, direction, shape_zyx, idx_zyx):
    ijk = np.array([idx_zyx[2], idx_zyx[1], idx_zyx[0]], float) * np.asarray(spacing)
    return np.asarray(origin) + np.asarray(direction).reshape(3, 3) @ ijk


def assert_mapping(vol, geom, shape_zyx, tol=1e-3):
    """Voxel->world mapping of the loaded volume equals the ground-truth geometry (checked at corners)."""
    assert vol.array.shape == tuple(shape_zyx)
    nz, ny, nx = shape_zyx
    for idx in [(0, 0, 0), (nz - 1, 0, 0), (0, ny - 1, 0), (0, 0, nx - 1), (nz - 1, ny - 1, nx - 1), (nz // 2, ny // 3, nx // 5)]:
        a = world_of_voxels(vol.spacing, vol.origin, vol.direction, shape_zyx, idx)
        b = world_of_voxels(geom.spacing, geom.origin, geom.direction, shape_zyx, idx)
        assert np.abs(a - b).max() < tol, (idx, a, b)
    assert np.allclose(vol.spacing, geom.spacing, atol=1e-4)
    assert np.allclose(vol.direction, geom.direction, atol=1e-4)
    assert np.allclose(vol.origin, geom.origin, atol=tol)
