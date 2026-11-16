"""Threshold / Otsu segmentation and label bookkeeping."""
from __future__ import annotations

import re
from typing import Optional

import numpy as np
import SimpleITK as sitk
from scipy import ndimage as ndi
from skimage import filters

_STRUCT26 = np.ones((3, 3, 3), dtype=bool)


def largest_component(mask: np.ndarray) -> np.ndarray:
    lab, n = ndi.label(mask, structure=_STRUCT26)
    if n == 0:
        return np.zeros_like(mask, dtype=bool)
    counts = np.bincount(lab.ravel())
    counts[0] = 0
    return lab == int(counts.argmax())


def fill_body(mask: np.ndarray) -> np.ndarray:
    """3D hole fill followed by per-axial-slice hole fill (closes cavities of a head cut at the neck)."""
    m = ndi.binary_fill_holes(mask)
    out = np.zeros_like(m)
    for k in range(m.shape[0]):
        out[k] = ndi.binary_fill_holes(m[k])
    return out | m


def remove_small(mask: np.ndarray, min_voxels: int) -> tuple[np.ndarray, int, int]:
    """Remove connected components smaller than min_voxels. Returns (mask, n_removed, voxels_removed)."""
    lab, n = ndi.label(mask, structure=_STRUCT26)
    if n == 0:
        return mask, 0, 0
    counts = np.bincount(lab.ravel())
    small = np.flatnonzero(counts < min_voxels)
    small = small[small != 0]
    if small.size == 0:
        return mask, 0, 0
    kill = np.isin(lab, small)
    return mask & ~kill, int(small.size), int(counts[small].sum())


def multiotsu_thresholds(arr: np.ndarray, classes: int = 3) -> list[float]:
    sample = np.asarray(arr[::2, ::2, ::2]).ravel().astype(np.float32)
    t = filters.threshold_multiotsu(sample, classes=classes, nbins=256)
    return [float(x) for x in t]


def otsu_threshold(arr: np.ndarray) -> float:
    sample = np.asarray(arr[::2, ::2, ::2]).ravel().astype(np.float32)
    return float(filters.threshold_otsu(sample, nbins=256))


def write_label_volume(labels: np.ndarray, spacing, origin, direction, path) -> None:
    from pathlib import Path

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    img = sitk.GetImageFromArray(np.ascontiguousarray(labels))
    img.SetSpacing(tuple(float(s) for s in spacing))
    img.SetOrigin(tuple(float(s) for s in origin))
    img.SetDirection(tuple(float(s) for s in np.asarray(direction, float).reshape(-1)))
    sitk.WriteImage(img, str(path), useCompression=True)


_KEYWORDS = [
    ("SKELETAL", ("mandible", "maxilla", "skull", "zygom", "nasal bone", "orbit", "cranium", "bone")),
    ("CARTILAGINOUS", ("cartilage", "septum")),
    ("MUSCULAR", ("masseter", "temporalis", "muscle", "platysma", "orbicularis")),
    ("SOFT_TISSUE", ("skin", "fat", "fascia", "soft")),
]


def classify_name(*names: Optional[str]) -> str:
    text = " ".join(n.lower() for n in names if n)
    text = re.sub(r"[_\-]+", " ", text)
    for cls, words in _KEYWORDS:
        if any(w in text for w in words):
            return cls
    return "OTHER"
