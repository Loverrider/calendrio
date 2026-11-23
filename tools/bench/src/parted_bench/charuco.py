"""Printable ChArUco A4 board (scale reference and lens intrinsics for the capture protocol)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

DICTIONARY_NAME = "DICT_5X5_100"
SQUARES_X, SQUARES_Y = 7, 5
SQUARE_MM = 35.0
MARKER_MM = 26.0
DPI = 300
A4_LANDSCAPE_MM = (297.0, 210.0)

SPEC = {
    "dictionary": DICTIONARY_NAME,
    "squares": [SQUARES_X, SQUARES_Y],
    "square_mm": SQUARE_MM,
    "marker_mm": MARKER_MM,
    "dpi": DPI,
    "page": "A4 landscape, print at 100% scale (no 'fit to page')",
}


def make_board() -> cv2.aruco.CharucoBoard:
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, DICTIONARY_NAME))
    return cv2.aruco.CharucoBoard((SQUARES_X, SQUARES_Y), SQUARE_MM / 1000, MARKER_MM / 1000, dictionary)


def board_image() -> np.ndarray:
    """Board only, with an integer number of pixels per square (about SQUARE_MM at DPI)."""
    square_px = round(SQUARE_MM / 25.4 * DPI)
    return make_board().generateImage((SQUARES_X * square_px, SQUARES_Y * square_px), marginSize=0, borderBits=1)


def page_image() -> np.ndarray:
    """White A4 landscape page at DPI with the board centred."""
    page_w = round(A4_LANDSCAPE_MM[0] / 25.4 * DPI)
    page_h = round(A4_LANDSCAPE_MM[1] / 25.4 * DPI)
    board = board_image()
    page = np.full((page_h, page_w), 255, np.uint8)
    y0, x0 = (page_h - board.shape[0]) // 2, (page_w - board.shape[1]) // 2
    page[y0 : y0 + board.shape[0], x0 : x0 + board.shape[1]] = board
    return page


def write_board(out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(page_image()).save(out, dpi=(DPI, DPI))
    return out


def detect(image: np.ndarray) -> int:
    """Number of ChArUco corners detected in an image (used by tests and sanity checks)."""
    corners, _, _, _ = cv2.aruco.CharucoDetector(make_board()).detectBoard(image)
    return 0 if corners is None else len(corners)
