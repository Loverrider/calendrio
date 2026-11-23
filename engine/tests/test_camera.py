"""Camera conventions: analytic sphere silhouette and marker positions vs an independent pinhole model."""

import math

import numpy as np
import pytest
from scene_factory import camera_spec, make_scene, sphere_spec

from parted_engine.render import Session
from parted_engine.scene import load_scene

SPP = 16


def render_rgba(tmp_path, spheres, cam):
    root = make_scene(tmp_path / "scene", spheres, [cam])
    return Session(load_scene(root), device="cpu").render(cam["name"], spp=SPP, hair=False).rgba


def analytic_circle_mask(w, h, radius_px):
    ys, xs = np.mgrid[0:h, 0:w]
    return (xs + 0.5 - w / 2) ** 2 + (ys + 0.5 - h / 2) ** 2 <= radius_px**2


def iou(a, b):
    return np.count_nonzero(a & b) / np.count_nonzero(a | b)


def project(point, cam):
    """Independent pinhole projection from the schema definition (look-at, vertical fov, y down in the image)."""
    p, t, up = (np.array(cam[k], float) for k in ("position", "target", "up"))
    f = (t - p) / np.linalg.norm(t - p)
    r = np.cross(f, up)
    r /= np.linalg.norm(r)
    u = np.cross(r, f)
    q = np.array(point, float) - p
    depth = q @ f
    focal_px = (cam["height"] / 2) / math.tan(math.radians(cam["fov_y_deg"]) / 2)
    return cam["width"] / 2 + focal_px * (q @ r) / depth, cam["height"] / 2 - focal_px * (q @ u) / depth


@pytest.mark.parametrize(
    "position, up, fov, w, h",
    [
        ((0, 0, 5), (0, 1, 0), 30.0, 256, 192),  # frontal
        ((5, 0, 0), (0, 1, 0), 30.0, 256, 192),  # camera on +X (yaw -90)
        ((0, 0, -4), (0, 1, 0), 60.0, 200, 300),  # back, portrait, wide fov
        ((0, 6, 0), (0, 0, -1), 40.0, 180, 180),  # from above, up vector along -Z
    ],
)
def test_sphere_silhouette_matches_analytic_circle(tmp_path, position, up, fov, w, h):
    r = 1.0
    d = float(np.linalg.norm(position))
    cam = camera_spec(position=position, up=up, fov_y_deg=fov, width=w, height=h)
    rgba = render_rgba(tmp_path, [sphere_spec("head", radius=r)], cam)
    radius_px = (h / 2) * math.tan(math.asin(r / d)) / math.tan(math.radians(fov) / 2)
    got = rgba[..., 3] > 0.5
    value = iou(got, analytic_circle_mask(w, h, radius_px))
    print(f"\nsilhouette IoU {position} fov {fov} {w}x{h}: {value:.5f} (R = {radius_px:.2f} px)")
    assert value >= 0.995
    # White emission, seen with the transparent film: premultiplied rgb equals alpha inside the disc.
    inside = analytic_circle_mask(w, h, radius_px * 0.8)
    np.testing.assert_allclose(rgba[inside][:, :3], 1.0, atol=1e-3)


MARKERS = {
    "red": ((0.0, 1.6, 0.0), (255, 0, 0)),
    "green": ((1.6, 0.0, 0.0), (0, 255, 0)),
    "blue": ((0.0, 0.0, 1.6), (0, 0, 255)),
}


def marker_mask(rgba, channel):
    rgb = rgba[..., :3]
    other = [i for i in range(3) if i != channel]
    return (rgba[..., 3] > 0.5) & (rgb[..., channel] > 0.5) & np.all(rgb[..., other] < 0.2, axis=-1)


@pytest.mark.parametrize(
    "position, up, markers, expectations",
    [
        # Camera on +Z: red marker (+Y) on top, green (+X) on the image right.
        ((0, 0, 6), (0, 1, 0), ["red", "green"], {"red": "up", "green": "right"}),
        # Camera on +X: red on top, blue (+Z, the face direction) on the image LEFT.
        ((6, 0, 0), (0, 1, 0), ["red", "blue"], {"red": "up", "blue": "left"}),
        # Oblique camera above-left: positions must match the independent projection.
        ((-3.0, 4.0, 3.0), (0, 1, 0), ["red", "green", "blue"], {}),
    ],
)
def test_marker_positions_axis_conversion(tmp_path, position, up, markers, expectations):
    spheres = [sphere_spec("head", radius=1.0)]
    for m in markers:
        centre, colour = MARKERS[m]
        spheres.append(sphere_spec(m, centre, 0.2, colour))
    cam = camera_spec(position=position, up=up, fov_y_deg=40.0, width=320, height=240)
    rgba = render_rgba(tmp_path, spheres, cam)
    cx, cy = cam["width"] / 2, cam["height"] / 2
    for name in markers:
        channel = ("red", "green", "blue").index(name)
        mask = marker_mask(rgba, channel)
        assert mask.sum() > 20, f"{name} marker not visible"
        ys, xs = np.nonzero(mask)
        got = (xs.mean() + 0.5, ys.mean() + 0.5)
        want = project(MARKERS[name][0], cam)
        print(f"\n{name} marker at {position}: got ({got[0]:.2f}, {got[1]:.2f}) want ({want[0]:.2f}, {want[1]:.2f})")
        assert math.dist(got, want) < 1.5
        side = expectations.get(name)
        if side == "up":
            assert got[1] < cy - 20 and abs(got[0] - cx) < 2
        elif side == "right":
            assert got[0] > cx + 20 and abs(got[1] - cy) < 2
        elif side == "left":
            assert got[0] < cx - 20 and abs(got[1] - cy) < 2
