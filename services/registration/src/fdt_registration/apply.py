"""Applying a transform: resample volumes into the fixed grid, move meshes and landmarks. (No QC gate here - for the gated
versions see ``qc.apply_checked`` / ``qc.fuse`` / ``qc.resample_checked``.)"""
from __future__ import annotations

from typing import Optional

import numpy as np
import SimpleITK as sitk

from .geometry import GridSpec, Volume, as_volume
from .transform import FIXED_TO_MOVING, MOVING_TO_FIXED, Transform

_INTERP = {"linear": sitk.sitkLinear, "nearest": sitk.sitkNearestNeighbor, "bspline": sitk.sitkBSpline}


def resample_volume(moving, grid, transform: Transform, interpolation: str = "linear", default_value: float = 0.0,
                    dtype=None) -> Volume:
    """Resample ``moving`` onto the FIXED ``grid`` (GridSpec / Volume / sitk image): value(x) = moving(T(x)).

    ``interpolation``: ``linear``, ``nearest`` (use for label volumes) or ``bspline`` (cubic). Voxels whose mapped position falls outside the moving volume get
    ``default_value``. Output dtype defaults to the input dtype (rounded for integer types)."""
    if interpolation not in _INTERP:
        raise ValueError(f"interpolation must be one of {sorted(_INTERP)}")
    mv = as_volume(moving)
    g = GridSpec.from_any(grid)
    src = mv.to_sitk(np.float32 if mv.array.dtype.kind in "iub" and interpolation != "nearest" else None)
    ref = g.to_sitk()
    out = sitk.Resample(src, ref, transform.to_sitk(), _INTERP[interpolation], float(default_value), src.GetPixelID())
    arr = sitk.GetArrayFromImage(out)
    want = np.dtype(dtype) if dtype is not None else mv.array.dtype
    if want.kind in "iu" and arr.dtype.kind == "f":
        arr = np.rint(arr)
    return Volume.like(g, arr.astype(want), name=mv.name, is_label=mv.is_label)


def transform_points(points, transform: Transform, direction: str = MOVING_TO_FIXED) -> np.ndarray:
    """Default: MOVING-frame points -> FIXED frame (landmarks/mesh of the moving scan), i.e. ``T^-1``."""
    return transform.apply_to_points(points, direction=direction)


def transform_mesh_vertices(vertices, transform: Transform, direction: str = MOVING_TO_FIXED) -> np.ndarray:
    """Vertices of a mesh defined in the moving frame -> fixed frame (default). Faces are unchanged; for a rigid/similarity
    transform with negative determinant faces would flip, which the QC forbids."""
    return transform.apply_to_points(vertices, direction=direction)


def transform_landmarks(landmarks, transform: Transform, direction: str = MOVING_TO_FIXED):
    """dict name->xyz or array (n,3) -> same container type, transformed."""
    if isinstance(landmarks, dict):
        names = list(landmarks)
        pts = transform.apply_to_points(np.array([landmarks[n] for n in names], float), direction=direction)
        return {n: p for n, p in zip(names, pts)}
    return transform.apply_to_points(landmarks, direction=direction)
