"""Synthetic subjects: rig definitions, camera maths, EXIF, and an end-to-end render checked against K/R/t."""

import json
import math
from pathlib import Path

import numpy as np
import pytest
from scene_factory import camera_spec, make_scene, sphere_spec

from parted_engine import synth_rig as sr
from parted_engine.glb import read_meshes
from parted_engine.scene import load_scene

RIGS = Path(__file__).resolve().parents[1] / "rigs"


# ------------------------------------------------------------------------------------- pure maths


@pytest.mark.parametrize("name, focal, dist", [("studio-50mm", 50, 1.6), ("phone-26mm", 26, 0.6)])
def test_shipped_rigs(name, focal, dist):
    rig = sr.load_rig(RIGS / f"{name}.json")
    assert rig.name == name
    assert {c.role for c in rig.cameras} == set(sr.ROLE_USE)
    assert all(c.focal35 == focal and c.distance_m == dist for c in rig.cameras)
    by_role = {c.role: c for c in rig.cameras}
    assert (by_role["right"].yaw_deg, by_role["left"].yaw_deg, by_role["back"].yaw_deg) == (90, -90, 180)
    assert by_role["top"].pitch_deg > 0
    assert by_role["front_reshot"].nominal_yaw_deg == 0 and by_role["front_reshot"].yaw_deg != 0


def test_rig_validation(tmp_path):
    def write(obj):
        p = tmp_path / "rig.json"
        p.write_text(json.dumps(obj))
        return p

    base = {"defaults": {"focal35": 50, "distance_m": 1, "width": 100, "height": 100}}
    with pytest.raises(sr.RigError, match="construction role"):
        sr.load_rig(write({**base, "cameras": [{"role": "front"}]}))
    with pytest.raises(sr.RigError, match="unknown role"):
        sr.load_rig(write({**base, "cameras": [{"role": "bogus"}]}))
    with pytest.raises(sr.RigError, match="missing"):
        sr.load_rig(write({"cameras": [{"role": "front"}]}))


def independent_pixel(point, position, target, up, f_px, w, h):
    """Pinhole projection straight from the look-at definition (as in test_camera.project)."""
    p, t, u0 = (np.array(v, float) for v in (position, target, up))
    f = (t - p) / np.linalg.norm(t - p)
    r = np.cross(f, u0)
    r /= np.linalg.norm(r)
    u = np.cross(r, f)
    q = np.array(point, float) - p
    return np.array([w / 2 + f_px * (q @ r) / (q @ f), h / 2 - f_px * (q @ u) / (q @ f)])


@pytest.mark.parametrize("yaw, pitch, roll", [(0, 0, 0), (90, 0, 0), (-45, 10, 0), (180, 0, 0), (0, 55, 0), (30, -20, 7)])
def test_krt_matches_look_at_projection(yaw, pitch, roll):
    target = np.array([0.1, 0.6, -0.05])
    pos = sr.camera_position(target, yaw, pitch, 9.0)
    up = sr.rolled_up(pos, target, roll)
    w, h = 640, 480
    fpx = sr.focal_px(35.0, w, h)
    k = sr.intrinsic_matrix(fpx, w, h)
    rot, t = sr.extrinsics(pos, target, up)
    assert np.allclose(rot @ rot.T, np.eye(3), atol=1e-12) and np.isclose(np.linalg.det(rot), 1.0)
    pts = target + np.array([[0.3, 0.2, 0.4], [-0.5, -0.1, 0.2], [0.0, 0.0, 0.0]])
    got = sr.project(k, rot, t, pts)
    for g, p in zip(got, pts):
        assert np.linalg.norm(g - independent_pixel(p, pos, target, up, fpx, w, h)) < 1e-6
    assert np.allclose(got[2], [w / 2, h / 2])  # the target is on the optical axis
    assert np.allclose(-rot.T @ t, pos)  # camera centre
    assert np.isclose(sr.fov_y_deg(fpx, h), math.degrees(2 * math.atan(h / 2 / fpx)))


def test_yaw_convention_matches_bench():
    target = np.zeros(3)
    assert np.allclose(sr.camera_position(target, 0, 0, 2), [0, 0, 2])  # front: camera on the face side (+Z)
    assert np.allclose(sr.camera_position(target, 90, 0, 2), [-2, 0, 0], atol=1e-12)  # subject's right = -X
    assert np.allclose(sr.camera_position(target, -90, 0, 2), [2, 0, 0], atol=1e-12)
    assert sr.camera_position(target, 0, 30, 2)[1] > 0  # positive pitch = camera above


def test_roll_banks_clockwise():
    pos, target = np.array([0.0, 0.0, 5.0]), np.zeros(3)
    up = sr.rolled_up(pos, target, 10.0)
    rot, _ = sr.extrinsics(pos, target, up)
    right_axis = rot[0]  # camera right in the scene
    assert np.isclose(np.degrees(np.arccos(np.clip(right_axis @ [1, 0, 0], -1, 1))), 10.0)
    assert right_axis[1] < 0  # the camera right axis dips: clockwise bank seen from behind


def test_focal_from_35mm_equivalent():
    # 36 x 24 frame: diagonal 43.27 mm -> f_px = focal35 * diag_px / 43.27
    assert math.isclose(sr.focal_px(50.0, 3000, 2000), 50 * math.hypot(3000, 2000) / 43.27)
    # portrait and landscape of the same pixel count give the same focal in pixels
    assert math.isclose(sr.focal_px(26.0, 3000, 4000), sr.focal_px(26.0, 4000, 3000))


def test_face_height_and_scale():
    t = np.linspace(0, 1, 200)
    strip = np.stack([np.zeros(200), 0.2 + 1.0 * t, 0.3 * np.ones(200)], axis=1)
    decoys = np.array([[0.5, -3.0, 0.3], [-0.5, 9.0, 0.3], [0.0, 7.0, -0.2]])  # off-midline / behind z = 0
    h = sr.face_height_units(np.vstack([strip, decoys]))
    assert math.isclose(h, 1.0, rel_tol=1e-9)
    assert math.isclose(sr.meters_per_unit_from_face(h), 0.185)
    with pytest.raises(sr.RigError):
        sr.face_height_units(decoys)


def test_exif_written_and_readable(tmp_path):
    rgb = np.full((60, 80, 3), 128, np.uint8)
    path = tmp_path / "a.jpg"
    sr.write_photo_jpeg(rgb, path, focal35=26.0, crop_factor=6.1)
    info = sr.read_photo_exif(path)
    assert info["focal_length_35mm"] == 26
    assert info["focal_length_mm"] == pytest.approx(26 / 6.1, abs=0.01)
    assert info["orientation"] == 1
    assert (info["pixel_width"], info["pixel_height"]) == (80, 60)


def test_composite_on_background():
    rgba = np.zeros((2, 2, 4), np.float32)
    rgba[0, 0] = [1.0, 1.0, 1.0, 1.0]  # opaque white
    rgba[0, 1] = [0.2, 0.0, 0.0, 0.5]  # half covered red (premultiplied)
    bg = np.array([0.5, 0.5, 0.5])
    out = sr.composite_on_background(rgba, bg)
    assert tuple(out[0, 0]) == (255, 255, 255)
    assert tuple(out[1, 1]) == tuple(sr.composite_on_background(np.zeros((1, 1, 4), np.float32), bg)[0, 0])
    assert out[0, 1, 0] > out[0, 1, 1]  # red tint survives the blend


# ------------------------------------------------------------------------------------- end to end


def test_synth_render_matches_ground_truth(tmp_path):
    from parted_engine.synth import run_synth

    markers = {"red": ((0.45, 0.3, 1.25), (255, 0, 0)), "green": ((-0.4, -0.35, 1.2), (0, 255, 0))}
    spheres = [sphere_spec("head", radius=1.0, color=(200, 200, 200))]
    spheres += [sphere_spec(n, c, 0.12, col) for n, (c, col) in markers.items()]
    root = make_scene(tmp_path / "scene", spheres, [camera_spec()])
    rig_path = tmp_path / "rig.json"
    rig_path.write_text(
        json.dumps(
            {
                "name": "unit-test",
                "crop_factor": 1.5,
                "defaults": {"focal35": 45, "distance_m": 0.75, "width": 480, "height": 640},
                "cameras": [
                    {"role": "front"},
                    {"role": "right", "yaw_deg": 90},
                    {"role": "left", "yaw_deg": -90, "focal35": 30, "distance_m": 0.6},
                    {"role": "three_quarter_left", "yaw_deg": -35, "pitch_deg": 12, "roll_deg": 4},
                ],
            }
        )
    )
    out = tmp_path / "subject"
    truth = run_synth(load_scene(root), sr.load_rig(rig_path), out, spp=16, device="cpu", date="2026-11-24")

    # Scale: 0.185 m / face height of the unit sphere's front midline strip (about 2 units).
    assert truth["meters_per_unit"] == pytest.approx(0.185 / truth["face_height_units"])
    assert truth["face_height_units"] == pytest.approx(2.0, abs=0.05)
    assert json.loads((out / "ground_truth.json").read_text())["schema"] == "parted-ground-truth/1"
    assert [c["role"] for c in truth["cameras"]] == ["front", "right", "left", "three_quarter_left"]
    assert len(read_meshes(out / "geometry.glb")) == 3

    for cam in truth["cameras"]:
        path = out / cam["file"]
        info = sr.read_photo_exif(path)
        assert info["focal_length_35mm"] == round(cam["focal35"])
        assert info["focal_length_mm"] == pytest.approx(cam["focal35"] / 1.5, abs=0.01)
        assert sr.sha256_bytes(path.read_bytes()) == cam["sha256"]

        from PIL import Image

        with Image.open(path) as img:
            assert img.size == (cam["width"], cam["height"])
            rgb = np.asarray(img.convert("RGB")).astype(int)
        k, rot, t = (np.array(cam[key]) for key in ("K", "R", "t"))
        for name, (centre, _) in markers.items():
            mask = (
                (rgb[..., 0] > 200) & (rgb[..., 1] < 70) & (rgb[..., 2] < 70)
                if name == "red"
                else (rgb[..., 1] > 200) & (rgb[..., 0] < 70) & (rgb[..., 2] < 70)
            )
            assert mask.sum() > 30, f"{cam['role']}: {name} marker not visible"
            ys, xs = np.nonzero(mask)
            got = np.array([xs.mean() + 0.5, ys.mean() + 0.5])
            want = sr.project(k, rot, t, centre)[0]
            err = float(np.linalg.norm(got - want))
            print(f"\n{cam['role']} {name}: got {got.round(2)} want {want.round(2)} err {err:.3f} px")
            assert err < 0.5


def test_manifest_validates_against_bench_rules():
    rig = sr.load_rig(RIGS / "studio-50mm.json")
    manifest = sr.build_manifest(rig, "2026-11-24", {c.role: "0" * 64 for c in rig.cameras}, 128)
    uses = {p["role"]: p["use"] for p in manifest["photos"]}
    assert uses["front"] == uses["right"] == uses["left"] == "construction"
    assert uses["back"] == uses["top"] == uses["three_quarter_left"] == "validation"
    assert uses["front_reshot"] == "noise_floor"
    assert manifest["synthetic"] is True and manifest["subject_id"] == "studio-50mm"
