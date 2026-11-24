"""Focal length from the ChArUco photo of a subject (principal point fixed at the image centre)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from .charuco import SPEC, make_board
from .common import BenchError, write_json
from .manifest import load_manifest, photo_path

MIN_CORNERS = 8
MIN_TILT_DEG = 10.0
CALIBRATION_FILE = "calibration.json"


def load_gray(path: Path) -> np.ndarray:
    with Image.open(path) as img:
        return np.asarray(ImageOps.exif_transpose(img).convert("L"))


def detect_corners(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(object points (N, 3) in metres, image points (N, 2) in pixels) of the detected ChArUco corners."""
    board = make_board()
    corners, ids, _, _ = cv2.aruco.CharucoDetector(board).detectBoard(gray)
    if corners is None or len(corners) < MIN_CORNERS:
        found = 0 if corners is None else len(corners)
        raise BenchError(f"ChArUco board not found ({found} corner(s) detected, need {MIN_CORNERS})")
    obj, img = board.matchImagePoints(corners, ids)
    return obj.reshape(-1, 3).astype(np.float64), img.reshape(-1, 2).astype(np.float64)


def _rms(obj: np.ndarray, img: np.ndarray, k: np.ndarray, dist: np.ndarray, rvec, tvec) -> float:
    proj, _ = cv2.projectPoints(obj, rvec, tvec, k, dist)
    return float(np.sqrt(np.mean(np.sum((proj.reshape(-1, 2) - img) ** 2, axis=1))))


def _initial_focal(obj: np.ndarray, img: np.ndarray, size: tuple[int, int]) -> float:
    """1D search of the focal length (log grid) minimising the PnP reprojection error."""
    w, h = size
    best, best_f = math.inf, float(max(w, h))
    for f in np.geomspace(0.3 * max(w, h), 6.0 * max(w, h), 80):
        k = np.array([[f, 0.0, w / 2], [0.0, f, h / 2], [0.0, 0.0, 1.0]])
        ok, rvec, tvec = cv2.solvePnP(obj, img, k, None, flags=cv2.SOLVEPNP_ITERATIVE)
        if not ok or float(tvec[2, 0]) <= 0:
            continue
        err = _rms(obj, img, k, np.zeros(5), rvec, tvec)
        if err < best:
            best, best_f = err, float(f)
    return best_f


def board_tilt_deg(obj: np.ndarray, rvec: np.ndarray) -> float:
    """Angle between the board normal and the optical axis (0 = fronto-parallel)."""
    rot, _ = cv2.Rodrigues(rvec)
    return math.degrees(math.acos(float(np.clip(abs(rot[2, 2]), 0.0, 1.0))))


def calibrate_points(obj: np.ndarray, img: np.ndarray, size: tuple[int, int], estimate_k1: bool = False) -> dict[str, Any]:
    """Estimate f (fx = fy, principal point at the centre) from one planar view; optionally radial k1.

    The board must be tilted: a fronto-parallel board cannot separate focal length from distance. k1 from a
    single view is weakly determined (it is coupled with f), so it is off unless requested.
    """
    w, h = size
    f0 = _initial_focal(obj, img, size)
    k0 = np.array([[f0, 0.0, w / 2], [0.0, f0, h / 2], [0.0, 0.0, 1.0]])
    flags = (
        cv2.CALIB_USE_INTRINSIC_GUESS
        | cv2.CALIB_FIX_PRINCIPAL_POINT
        | cv2.CALIB_FIX_ASPECT_RATIO
        | cv2.CALIB_ZERO_TANGENT_DIST
        | cv2.CALIB_FIX_K2
        | cv2.CALIB_FIX_K3
    )
    if not estimate_k1:
        flags |= cv2.CALIB_FIX_K1
    _, k, dist, rvecs, tvecs = cv2.calibrateCamera(
        [obj.astype(np.float32)], [img.astype(np.float32)], (w, h), k0, np.zeros(5), flags=flags
    )
    rms = _rms(obj, img, k, dist, rvecs[0], tvecs[0])
    return {
        "focal_px": float(k[0, 0]),
        "k1": float(dist.ravel()[0]),
        "reprojection_rms_px": rms,
        "board_tilt_deg": board_tilt_deg(obj, rvecs[0]),
        "n_corners": len(obj),
        "image_size": [w, h],
        "principal_point": [w / 2, h / 2],
    }


def calibrate_subject(subject_dir: Path, estimate_k1: bool = False) -> tuple[Path, dict[str, Any]]:
    manifest = load_manifest(subject_dir)
    photos = [p for p in manifest["photos"] if p["role"] == "charuco"]
    if not photos:
        raise BenchError("manifest has no photo with role 'charuco'")
    path = photo_path(subject_dir, photos[0])
    if not path.is_file():
        raise BenchError(f"charuco photo not found: {path}")
    gray = load_gray(path)
    obj, img = detect_corners(gray)
    result = calibrate_points(obj, img, (gray.shape[1], gray.shape[0]), estimate_k1)
    warnings = []
    if result["board_tilt_deg"] < MIN_TILT_DEG:
        warnings.append(
            f"board is nearly fronto-parallel (tilt {result['board_tilt_deg']:.1f} deg < {MIN_TILT_DEG:g}): "
            "focal length and distance are poorly separated; tilt the board 20-40 degrees and retake"
        )
    calibration = {
        "schema": "parted-calibration/1",
        "status": "measured",
        "photo": photos[0]["file"],
        "board": SPEC,
        "estimate_k1": bool(estimate_k1),
        "warnings": warnings,
        **result,
    }
    target = subject_dir / CALIBRATION_FILE
    write_json(target, calibration)
    return target, calibration
