"""Moving -> fixed, active transforms of column vectors in LPS mm.

FRE (fitted landmarks), nearest-neighbour residual and held-out TRE are separate
quantities. A low optimization residual is never labelled anatomical accuracy.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np
from scipy.spatial import cKDTree


@dataclass
class RegistrationResult:
    matrix: np.ndarray
    method: str
    iterations: int = 1
    metrics: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"matrix_moving_to_fixed_lps": self.matrix.tolist(), "method": self.method,
                "iterations": self.iterations, "metrics": self.metrics,
                "data_status": "ESTIMATED", "warnings": [
                    "Not clinically validated; registration is an estimated alignment", *self.warnings]}


def _points(value, name: str, minimum: int = 3) -> np.ndarray:
    a = np.asarray(value, dtype=np.float64)
    if a.ndim != 2 or a.shape[1] != 3 or len(a) < minimum or not np.isfinite(a).all():
        raise ValueError(f"{name} must contain at least {minimum} finite LPS-mm points (N,3)")
    return a


def validate_rigid(matrix) -> np.ndarray:
    m = np.asarray(matrix, dtype=np.float64)
    if m.shape != (4, 4) or not np.isfinite(m).all():
        raise ValueError("transform must be a finite 4x4 matrix")
    if not np.allclose(m[3], [0, 0, 0, 1], atol=1e-8):
        raise ValueError("invalid homogeneous transform")
    r = m[:3, :3]
    if not np.allclose(r.T @ r, np.eye(3), atol=1e-6) or not np.isclose(np.linalg.det(r), 1, atol=1e-6):
        raise ValueError("transform must be rigid with determinant +1 (no scale or reflection)")
    return m


def apply_transform(points, matrix) -> np.ndarray:
    p = _points(points, "points", 1)
    m = validate_rigid(matrix)
    return p @ m[:3, :3].T + m[:3, 3]


def _fit(moving: np.ndarray, fixed: np.ndarray) -> np.ndarray:
    if moving.shape != fixed.shape:
        raise ValueError("paired landmarks must have the same shape")
    cm, cf = moving.mean(axis=0), fixed.mean(axis=0)
    a, b = moving - cm, fixed - cf
    if np.linalg.matrix_rank(a, tol=1e-8) < 2 or np.linalg.matrix_rank(b, tol=1e-8) < 2:
        raise ValueError("landmarks must not be coincident or collinear")
    u, _, vt = np.linalg.svd(a.T @ b)
    correction = np.eye(3)
    correction[2, 2] = np.linalg.det(vt.T @ u.T)
    r = vt.T @ correction @ u.T
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = r, cf - r @ cm
    return validate_rigid(m)


def _stats(errors: np.ndarray) -> dict:
    return {"n": len(errors), "rms_mm": float(np.sqrt(np.mean(errors ** 2))),
            "mean_mm": float(errors.mean()), "max_mm": float(errors.max()),
            "p95_mm": float(np.percentile(errors, 95))}


def validation_metrics(matrix, moving=None, fixed=None, *, fitted_moving=None, fitted_fixed=None) -> Optional[dict]:
    if moving is None and fixed is None:
        return None
    if moving is None or fixed is None:
        raise ValueError("both moving and fixed validation landmarks are required")
    a, b = _points(moving, "validation moving", 1), _points(fixed, "validation fixed", 1)
    if a.shape != b.shape:
        raise ValueError("validation landmark counts must match")
    if fitted_moving is not None:
        for p, q in zip(a, b):
            reused = np.linalg.norm(fitted_moving - p, axis=1) < 1e-6
            reused &= np.linalg.norm(fitted_fixed - q, axis=1) < 1e-6
            if reused.any():
                raise ValueError("validation landmarks must be independent of fitted landmarks")
    return _stats(np.linalg.norm(apply_transform(a, matrix) - b, axis=1))


def fit_landmarks(moving, fixed, *, max_rms_mm: float = 5.0,
                  validation_moving=None, validation_fixed=None) -> RegistrationResult:
    a, b = _points(moving, "moving landmarks"), _points(fixed, "fixed landmarks")
    m = _fit(a, b)
    fre = _stats(np.linalg.norm(apply_transform(a, m) - b, axis=1))
    if not np.isfinite(max_rms_mm) or max_rms_mm <= 0:
        raise ValueError("max_rms_mm must be positive and finite")
    if fre["rms_mm"] > max_rms_mm:
        raise ValueError(f"landmark FRE {fre['rms_mm']:.3f} mm exceeds {max_rms_mm:g} mm")
    tre = validation_metrics(m, validation_moving, validation_fixed, fitted_moving=a, fitted_fixed=b)
    return RegistrationResult(m, "landmarks", metrics={"fre": fre, "validation_tre": tre},
                              warnings=["FRE measures fitted landmarks, not independent target accuracy"])


def _sample(points: np.ndarray, limit: int) -> np.ndarray:
    return points[np.linspace(0, len(points) - 1, min(limit, len(points)), dtype=int)]


def register_surfaces(moving, fixed, *, initial=None, max_iterations: int = 100,
                      max_correspondence_mm: float = 20.0, trim_fraction: float = 0.8,
                      min_overlap: float = 0.25, max_rms_mm: float = 5.0,
                      check_cancel: Optional[Callable] = None) -> RegistrationResult:
    """Trimmed point-to-point ICP. Requires similar anatomy and a reasonable initial pose."""
    a, b = _sample(_points(moving, "moving surface"), 8000), _sample(_points(fixed, "fixed surface"), 20000)
    if not 1 <= max_iterations <= 1000:
        raise ValueError("max_iterations must be 1..1000")
    if not (0 < trim_fraction <= 1 and 0 < min_overlap <= 1):
        raise ValueError("trim_fraction and min_overlap must be in (0,1]")
    if not np.isfinite([max_correspondence_mm, max_rms_mm]).all() or min(max_correspondence_mm, max_rms_mm) <= 0:
        raise ValueError("distance limits must be positive and finite")
    m = validate_rigid(initial).copy() if initial is not None else np.eye(4)
    if initial is None:
        m[:3, 3] = b.mean(axis=0) - a.mean(axis=0)
    tree = cKDTree(b)
    previous = np.inf
    converged = False
    for iteration in range(max_iterations):
        if check_cancel:
            check_cancel()
        current = apply_transform(a, m)
        distance, index = tree.query(current)
        valid = np.flatnonzero(distance <= max_correspondence_mm)
        if len(valid) < 3 or len(valid) / len(a) < min_overlap:
            raise ValueError("insufficient surface overlap within correspondence distance")
        keep = valid[np.argsort(distance[valid])[:max(3, int(len(valid) * trim_fraction))]]
        delta = _fit(current[keep], b[index[keep]])
        m = validate_rigid(delta @ m)
        rms = float(np.sqrt(np.mean(np.linalg.norm(apply_transform(a[keep], m) - b[index[keep]], axis=1) ** 2)))
        if np.linalg.norm(delta - np.eye(4)) < 1e-5 or abs(previous - rms) < 1e-7:
            converged = True
            break
        previous = rms
    if not converged:
        raise ValueError("surface ICP did not converge within the iteration limit")
    distance, _ = tree.query(apply_transform(a, m))
    valid = distance[distance <= max_correspondence_mm]
    if len(valid) < 3 or len(valid) / len(a) < min_overlap:
        raise ValueError("insufficient final surface overlap")
    trimmed = np.sort(valid)[:max(3, int(len(valid) * trim_fraction))]
    stats = _stats(trimmed)
    if stats["rms_mm"] > max_rms_mm:
        raise ValueError(f"ICP trimmed residual {stats['rms_mm']:.3f} mm exceeds {max_rms_mm:g} mm")
    return RegistrationResult(m, "surface_icp", iteration + 1, {
        "trimmed_nearest_neighbour": stats, "overlap_fraction": len(valid) / len(a),
        "moving_samples": len(a), "fixed_samples": len(b), "trim_fraction": trim_fraction,
        "validation_tre": None,
    }, ["ICP finds a local optimum; align corresponding anatomy and inspect the overlay",
        "Nearest-neighbour residual and overlap do not measure independent target accuracy"])
