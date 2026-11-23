import json
import math
from io import BytesIO

import numpy as np
from PIL import Image
from scene_factory import camera_spec, make_scene, sphere_spec

from parted_engine import cli, parity


def disc(w, h, cx, cy, r):
    ys, xs = np.mgrid[0:h, 0:w]
    return (xs + 0.5 - cx) ** 2 + (ys + 0.5 - cy) ** 2 <= r * r


def test_iou_and_boundary_fscore_basics():
    a = disc(100, 100, 50, 50, 30)
    assert parity.iou(a, a) == 1.0
    assert parity.iou(a, ~a) == 0.0
    assert parity.iou(np.zeros_like(a), np.zeros_like(a)) == 1.0
    shifted = disc(100, 100, 52, 50, 30)
    assert 0.9 < parity.iou(a, shifted) < 0.99
    assert parity.boundary_fscore(a, a, 1.0) == 1.0
    assert parity.boundary_fscore(a, shifted, 3.0) == 1.0  # shift of 2 px is inside the 3 px tolerance
    assert parity.boundary_fscore(a, shifted, 1.0) < 1.0
    assert parity.boundary_fscore(a, disc(100, 100, 50, 50, 10), 2.0) < 0.5
    assert parity.boundary_fscore(a, np.zeros_like(a), 2.0) == 0.0


def png_bytes(mask: np.ndarray) -> bytes:
    rgba = np.zeros(mask.shape + (4,), np.uint8)
    rgba[mask] = (200, 150, 120, 255)
    buf = BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return buf.getvalue()


def test_parity_command_passes_for_matching_web_render_and_fails_for_shifted_one(tmp_path, capsys):
    w, h, fov, d, r = 160, 120, 30.0, 5.0, 1.0
    radius_px = (h / 2) * math.tan(math.asin(r / d)) / math.tan(math.radians(fov) / 2)

    def scene_with(web_mask, name):
        return make_scene(
            tmp_path / name, [sphere_spec("head", radius=r)], [camera_spec(width=w, height=h, fov_y_deg=fov)],
            reference_web={"front.png": png_bytes(web_mask), "front.nohair.png": png_bytes(web_mask)},
        )

    good = scene_with(disc(w, h, w / 2, h / 2, radius_px), "good")
    out = tmp_path / "good_out"
    assert cli.main(["parity", str(good), "--out", str(out), "--spp", "8", "--device", "cpu"]) == 0
    report = json.loads((out / "parity.json").read_text())
    c = report["cameras"]["front"]
    print(f"\nparity synthetic: IoU head-only {c['iou_head_only']:.5f}, F {c['fscore_head_only']:.5f}")
    assert report["passed"] and c["iou_head_only"] >= 0.99 and c["fscore_head_only"] >= 0.99
    assert c["tolerance_px"] == 0.01 * math.hypot(w, h)
    md = (out / "parity.md").read_text(encoding="utf-8")
    assert "front" in md and "SUPERATO" in md
    assert (out / "front.diff.png").is_file()

    bad = scene_with(disc(w, h, w / 2 + 8, h / 2, radius_px), "bad")
    assert cli.main(["parity", str(bad), "--out", str(tmp_path / "bad_out"), "--spp", "8", "--device", "cpu"]) == 1
    assert "PARITY FAILED" in capsys.readouterr().out


def test_parity_without_references_is_an_error(tmp_path, capsys):
    root = make_scene(tmp_path / "s", [sphere_spec("head")], [camera_spec(width=32, height=32)])
    assert cli.main(["parity", str(root), "--out", str(tmp_path / "o"), "--device", "cpu"]) == 1
    assert "no camera has reference_web" in capsys.readouterr().err
