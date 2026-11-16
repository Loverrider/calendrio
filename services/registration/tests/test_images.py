import numpy as np
import pytest
import SimpleITK as sitk

from fdt_registration import apply_transform, register_images, transform_image_geometry


def image():
    z, y, x = np.mgrid[:40, :48, :40]
    values = (np.exp(-((x-14)**2/40 + (y-17)**2/80 + (z-19)**2/60)) * 100 +
              np.exp(-((x-27)**2/20 + (y-31)**2/40 + (z-12)**2/25)) * 60)
    img = sitk.GetImageFromArray(values.astype(np.float32))
    img.SetSpacing((1.2, 1.5, 2.0))
    img.SetOrigin((-21.5, -30.0, 7.0))
    return img


def test_image_registration_transform_direction_is_moving_to_fixed():
    fixed = image()
    moving = sitk.Image(fixed)
    offset = np.array([9.0, -6.0, 4.0])
    moving.SetOrigin(tuple(np.array(fixed.GetOrigin()) + offset))
    result = register_images(fixed, moving)
    point = moving.TransformIndexToPhysicalPoint((14, 17, 19))
    expected = fixed.TransformIndexToPhysicalPoint((14, 17, 19))
    np.testing.assert_allclose(apply_transform([point], result.matrix)[0], expected, atol=1.0)
    assert result.metrics["validation_tre"] is None
    assert result.metrics["overlap_fraction"] > 0.8


def test_geometry_transform_preserves_all_voxels_and_physical_locations():
    img = image()
    matrix = np.array([[0, -1, 0, 5], [1, 0, 0, -8], [0, 0, 1, 3], [0, 0, 0, 1]], float)
    moved = transform_image_geometry(img, matrix)
    np.testing.assert_array_equal(sitk.GetArrayFromImage(moved), sitk.GetArrayFromImage(img))
    index = (7, 13, 22)
    expected = apply_transform([img.TransformIndexToPhysicalPoint(index)], matrix)[0]
    np.testing.assert_allclose(moved.TransformIndexToPhysicalPoint(index), expected)
    assert moved.GetSpacing() == img.GetSpacing()


def test_constant_intensity_rejected():
    constant = sitk.Image([16, 16, 16], sitk.sitkFloat32)
    with pytest.raises(ValueError, match="non-constant"):
        register_images(constant, constant)


def test_image_registration_cancellation_propagates():
    def cancel():
        raise InterruptedError("cancelled")
    with pytest.raises(InterruptedError):
        register_images(image(), image(), check_cancel=cancel)


def test_initial_pose_with_rotation_uses_the_correct_center_and_inverse():
    fixed = image()
    angle = np.deg2rad(8)
    c, s = np.cos(angle), np.sin(angle)
    pose = np.array([[c,-s,0,5], [s,c,0,-3], [0,0,1,4], [0,0,0,1]], float)
    moving = transform_image_geometry(fixed, pose)
    result = register_images(fixed, moving, initial=np.linalg.inv(pose))
    indices = [(14, 17, 19), (27, 31, 12)]
    mapped = apply_transform([moving.TransformIndexToPhysicalPoint(index) for index in indices], result.matrix)
    expected = [fixed.TransformIndexToPhysicalPoint(index) for index in indices]
    np.testing.assert_allclose(mapped, expected, atol=1.0)
