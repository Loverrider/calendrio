"""ChArUco calibration on a board image rendered with a known pinhole (OpenCV perspective warp)."""

from __future__ import annotations

import json
import math

import cv2
import numpy as np
import pytest
from PIL import Image

from parted_bench.calibrate import calibrate_subject, detect_corners
from parted_bench.charuco import SQUARE_MM, board_image
from parted_bench.cli import main
from parted_bench.common import BenchError

SIZE = (2000, 1500)


def rotation(rx_deg: float, ry_deg: float) -> np.ndarray:
    rvec = np.array([math.radians(rx_deg), math.radians(ry_deg), 0.0])
    return cv2.Rodrigues(rvec)[0]


def render_board(f_px: float, tilt: tuple[float, float], distance: float = 0.55, size=SIZE, k1: float = 0.0) -> np.ndarray:
    """Pinhole view of the printed board (plane Z = 0, board centre on the optical axis), grey surroundings."""
    board = board_image()
    h_px, w_px = board.shape
    metres_per_px = SQUARE_MM / 1000 / (w_px / 7)
    centre = np.array([w_px / 2 * metres_per_px, h_px / 2 * metres_per_px, 0.0])
    rot = rotation(*tilt)
    t = -rot @ centre + np.array([0.0, 0.0, distance])
    k = np.array([[f_px, 0, size[0] / 2], [0, f_px, size[1] / 2], [0, 0, 1.0]])
    s = np.diag([metres_per_px, metres_per_px, 1.0])
    homography = k @ np.column_stack([rot[:, 0], rot[:, 1], t]) @ s
    image = cv2.warpPerspective(board, homography, size, flags=cv2.INTER_LINEAR, borderValue=190)
    if k1:  # OpenCV radial model x_d = x_u (1 + k1 r_u^2): for every output pixel find the undistorted source pixel
        xs, ys = np.meshgrid(np.arange(size[0]), np.arange(size[1]))
        xd, yd = (xs - size[0] / 2) / f_px, (ys - size[1] / 2) / f_px
        xu, yu = xd.copy(), yd.copy()
        for _ in range(10):
            factor = 1 + k1 * (xu * xu + yu * yu)
            xu, yu = xd / factor, yd / factor
        map_x = (xu * f_px + size[0] / 2).astype(np.float32)
        map_y = (yu * f_px + size[1] / 2).astype(np.float32)
        image = cv2.remap(image, map_x, map_y, cv2.INTER_LINEAR, borderValue=190)
    return image


def make_subject(tmp_path, image: np.ndarray):
    folder = tmp_path / "calib-subject"
    folder.mkdir()
    Image.fromarray(image).save(folder / "charuco.png")
    manifest = {
        "schema": "parted-subject/1", "subject_id": "calib-subject", "synthetic": True,
        "consent": {"given": True, "date": "2026-11-24", "scope": ["benchmark"]},
        "scale_reference": "charuco-a4",
        "photos": [{"file": "charuco.png", "role": "charuco", "use": "calibration"}],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return folder


@pytest.mark.parametrize("f_px, tilt", [(2000.0, (20, 25)), (1500.0, (-15, 30)), (3000.0, (25, -20)), (1200.0, (30, 10))])
def test_focal_recovered_within_two_percent(tmp_path, f_px, tilt):
    distance = 0.55 * f_px / 2000.0  # keep the board about the same size in the image
    folder = make_subject(tmp_path, render_board(f_px, tilt, distance))
    _, result = calibrate_subject(folder)
    error = 100 * abs(result["focal_px"] - f_px) / f_px
    print(f"\nf = {f_px:.0f} px, tilt {tilt}: estimated {result['focal_px']:.1f} px ({error:.3f} %), "
          f"RMS {result['reprojection_rms_px']:.3f} px, tilt {result['board_tilt_deg']:.1f} deg")
    assert error < 2.0
    assert result["reprojection_rms_px"] < 1.0
    assert result["status"] == "measured" and result["warnings"] == []
    assert result["principal_point"] == [SIZE[0] / 2, SIZE[1] / 2]


def test_calibration_json_written_via_cli(tmp_path, capsys):
    folder = make_subject(tmp_path, render_board(2000.0, (20, 25)))
    assert main(["calibrate", str(folder)]) == 0
    data = json.loads((folder / "calibration.json").read_text())
    assert data["schema"] == "parted-calibration/1" and data["status"] == "measured"
    assert data["photo"] == "charuco.png" and data["n_corners"] >= 20
    assert abs(data["focal_px"] - 2000.0) < 40
    capsys.readouterr()


def test_k1_estimation_is_optional(tmp_path):
    folder = make_subject(tmp_path, render_board(2000.0, (20, 25), k1=-0.05))
    _, with_k1 = calibrate_subject(folder, estimate_k1=True)
    # One planar view couples k1 and f: only the sign and order of magnitude of k1 are expected.
    assert with_k1["estimate_k1"] is True and -0.12 < with_k1["k1"] < -0.02
    assert abs(with_k1["focal_px"] - 2000.0) < 2000 * 0.05
    _, without = calibrate_subject(folder)
    assert without["k1"] == 0.0


def test_fronto_parallel_board_is_flagged(tmp_path):
    folder = make_subject(tmp_path, render_board(2000.0, (0, 0)))
    _, result = calibrate_subject(folder)
    assert result["board_tilt_deg"] < 10 and result["warnings"]


def test_missing_board_or_photo(tmp_path):
    blank = np.full((600, 800), 128, np.uint8)
    with pytest.raises(BenchError, match="not found"):
        detect_corners(blank)
    folder = make_subject(tmp_path, blank)
    with pytest.raises(BenchError, match="not found"):
        calibrate_subject(folder)
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["photos"][0]["role"] = "gray_card"
    (folder / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(BenchError, match="charuco"):
        calibrate_subject(folder)
