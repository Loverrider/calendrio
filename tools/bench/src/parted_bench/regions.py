"""Region masks from the multiclass segmentation."""

from __future__ import annotations

import cv2
import numpy as np

from .models import CAT_FACE_SKIN, CAT_HAIR

REGIONS = ("head", "hair", "face_skin", "hairline")
HAIRLINE_BAND_FRACTION = 0.03  # of the face-skin bbox height


def region_masks(cats: np.ndarray) -> dict[str, np.ndarray]:
    hair = cats == CAT_HAIR
    face = cats == CAT_FACE_SKIN
    head = hair | face
    hairline = np.zeros_like(hair)
    rows = np.flatnonzero(face.any(axis=1))
    if rows.size and hair.any():
        face_height = int(rows[-1] - rows[0] + 1)
        band = max(2, round(HAIRLINE_BAND_FRACTION * face_height))
        radius = max(1, round(band / 2))
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
        hairline = (
            cv2.dilate(hair.astype(np.uint8), kernel).astype(bool)
            & cv2.dilate(face.astype(np.uint8), kernel).astype(bool)
        )
    return {"head": head, "hair": hair, "face_skin": face, "hairline": hairline}
