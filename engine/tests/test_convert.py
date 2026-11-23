import math

import numpy as np
import pytest

from parted_engine import convert as c


def test_axis_conversion_basis_vectors():
    np.testing.assert_allclose(c.scene_to_blender([1, 0, 0]), [1, 0, 0])
    np.testing.assert_allclose(c.scene_to_blender([0, 1, 0]), [0, 0, 1])  # scene up -> Blender up
    np.testing.assert_allclose(c.scene_to_blender([0, 0, 1]), [0, -1, 0])  # face (+Z) -> Blender -Y (front view)
    np.testing.assert_allclose(c.scene_to_blender([[1, 2, 3], [4, 5, 6]]), [[1, -3, 2], [4, -6, 5]])


def test_axis_conversion_is_a_proper_rotation_and_invertible():
    assert math.isclose(np.linalg.det(c.SCENE_TO_BLENDER), 1.0)
    np.testing.assert_allclose(c.SCENE_TO_BLENDER @ c.SCENE_TO_BLENDER.T, np.eye(3), atol=1e-12)
    v = np.random.default_rng(1).normal(size=(10, 3))
    np.testing.assert_allclose(c.blender_to_scene(c.scene_to_blender(v)), v, atol=1e-12)


def test_camera_on_plus_z_looks_at_origin_with_x_right_and_y_up():
    m = c.camera_matrix_blender([0, 0, 5], [0, 0, 0], [0, 1, 0])
    rot = m[:3, :3]
    assert math.isclose(np.linalg.det(rot), 1.0)
    np.testing.assert_allclose(rot @ rot.T, np.eye(3), atol=1e-12)
    np.testing.assert_allclose(m[:3, 3], [0, -5, 0])  # scene +Z = Blender -Y
    np.testing.assert_allclose(-rot[:, 2], [0, 1, 0])  # view direction towards the origin
    np.testing.assert_allclose(rot[:, 0], c.scene_to_blender([1, 0, 0]))  # image right = scene +X
    np.testing.assert_allclose(rot[:, 1], c.scene_to_blender([0, 1, 0]))  # image up = scene +Y


def test_camera_on_plus_x_has_scene_minus_z_on_the_image_right():
    # Subject faces +Z; a camera at +X (yaw -90, the subject's left side) sees the nose on the image left.
    m = c.camera_matrix_blender([5, 0, 0], [0, 0, 0], [0, 1, 0])
    np.testing.assert_allclose(m[:3, 0], c.scene_to_blender([0, 0, -1]), atol=1e-12)
    np.testing.assert_allclose(m[:3, 1], c.scene_to_blender([0, 1, 0]), atol=1e-12)


def test_camera_up_parallel_to_view_is_rejected():
    with pytest.raises(ValueError):
        c.camera_matrix_blender([0, 5, 0], [0, 0, 0], [0, 1, 0])
    with pytest.raises(ValueError):
        c.camera_matrix_blender([1, 1, 1], [1, 1, 1], [0, 1, 0])


def test_sun_matrix_z_points_to_the_light_and_is_orthonormal():
    for d in ([0, 1, 0], [0, 0, 1], [1, 1, 1], [0, -1, 0]):
        m = c.sun_matrix_blender(d)
        np.testing.assert_allclose(m[:3, 2], c.scene_to_blender(np.array(d) / np.linalg.norm(d)), atol=1e-12)
        np.testing.assert_allclose(m[:3, :3] @ m[:3, :3].T, np.eye(3), atol=1e-12)
        assert math.isclose(np.linalg.det(m[:3, :3]), 1.0)


def test_colour_helpers():
    np.testing.assert_allclose(c.hex_to_srgb("#ff8000"), [1.0, 128 / 255, 0.0])
    np.testing.assert_allclose(c.srgb_to_linear([0, 1]), [0, 1])
    assert math.isclose(float(c.srgb_to_linear(0.5)), 0.21404114, rel_tol=1e-6)
    x = np.linspace(0, 1, 11)
    np.testing.assert_allclose(c.linear_to_srgb(c.srgb_to_linear(x)), x, atol=1e-12)
    with pytest.raises(ValueError):
        c.hex_to_srgb("ff8000")


def test_melanin_mapping_is_the_inverse_of_cycles():
    assert c.melanin_to_cycles(0.0, 0.0) == (0.0, 0.0)
    for eu, ph in ((0.3, 0.1), (1.2, 0.0), (0.0, 0.8)):
        m, r = c.melanin_to_cycles(eu, ph)
        total = -math.log(1.0 - m)  # what Cycles recovers
        assert math.isclose(total * (1 - r), eu, abs_tol=1e-12)
        assert math.isclose(total * r, ph, abs_tol=1e-12)


def test_fov_and_light_factors():
    assert math.isclose(c.fov_y_rad(90.0), math.pi / 2)
    assert math.isclose(c.HEMISPHERE_RADIANCE_PER_INTENSITY, 1 / math.pi)
    assert c.SUN_STRENGTH_PER_INTENSITY == 1.0


def test_catmull_rom_tessellation_matches_hand_computed_points():
    """3-point curve P0=(0,0,0), P1=(1,1,0), P2=(2,0,1), radii 0.4/0.2/0.1, 4 segments (t = 0, .5, 1, 1.5, 2).

    Hand computation with the web shader's formulas (Hermite, m = 0.5 * (next - previous), reflected ghosts):
      t=0.5 (span 0, before = 2a - b = (-1,-1,0), after = P2): (0.5, 0.625, -0.0625)
      t=1.5 (span 1, before = P0, after = 2b - a = (3,-1,2)):   (1.5, 0.625, 0.4375)
    """
    pts = np.array([[0, 0, 0], [1, 1, 0], [2, 0, 1]], dtype=np.float32)
    rad = np.array([0.4, 0.2, 0.1], dtype=np.float32)
    p, r = c.tessellate_catmull_rom([3], pts, rad, 4)
    assert p.shape == (5, 3) and r.shape == (5,)
    np.testing.assert_allclose(p[0], [0, 0, 0], atol=1e-6)  # interpolates the control points
    np.testing.assert_allclose(p[2], [1, 1, 0], atol=1e-6)
    np.testing.assert_allclose(p[4], [2, 0, 1], atol=1e-6)  # last sample is the last knot
    np.testing.assert_allclose(p[1], [0.5, 0.625, -0.0625], atol=1e-6)
    np.testing.assert_allclose(p[3], [1.5, 0.625, 0.4375], atol=1e-6)
    np.testing.assert_allclose(r, [0.4, 0.3, 0.2, 0.15, 0.1], atol=1e-6)  # linear between knots


def test_tessellation_handles_mixed_counts_in_order_and_straight_lines():
    pts = np.array([[0, 0, 0], [0, 1, 0], [0, 2, 0], [5, 0, 0], [6, 0, 0]], dtype=np.float32)
    rad = np.array([1, 1, 1, 2, 3], dtype=np.float32)
    p, r = c.tessellate_catmull_rom([3, 2], pts, rad, 8)
    p, r = p.reshape(2, 9, 3), r.reshape(2, 9)
    np.testing.assert_allclose(p[0, :, 1], np.linspace(0, 2, 9), atol=1e-6)  # collinear stays uniform
    np.testing.assert_allclose(p[1, :, 0], np.linspace(5, 6, 9), atol=1e-6)  # 2-point curve = line
    np.testing.assert_allclose(r[1], np.linspace(2, 3, 9), atol=1e-6)
    assert c.hair_segments("low") == 21 and c.hair_segments("desktop") == 32 and c.hair_segments(None) == 32
