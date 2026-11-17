"""Shared helpers for the registration tests."""
import itertools

import numpy as np

from fdt_registration import GridSpec, Transform


def probe_points(grid: GridSpec, frac=(0.3, 0.7)) -> np.ndarray:
    """8 points spread over the volume (corners of the inner box spanning 30-70 % of the extent)."""
    c = grid.corners()
    lo, hi = c.min(0), c.max(0)
    return np.array([lo + np.array(f) * (hi - lo) for f in itertools.product(frac, frac, frac)])


def smooth_field(grid: GridSpec, amp: float) -> np.ndarray:
    c = grid.coordinates()
    cx, L = grid.centre(), np.ptp(grid.corners(), axis=0)
    r = c - cx
    env = np.exp(-((r**2).sum(-1)) / (2 * (0.5 * L.mean()) ** 2))
    u = np.zeros(c.shape)
    u[..., 0] = amp * np.sin(2 * np.pi * r[..., 1] / L[1]) * env
    u[..., 1] = 0.8 * amp * np.sin(2 * np.pi * r[..., 2] / L[2]) * env
    u[..., 2] = 0.8 * amp * np.sin(2 * np.pi * r[..., 0] / L[0]) * env
    return u.astype(np.float32)


def measure(name: str, value) -> None:
    """Print a measured accuracy number (collect with ``pytest -s | grep MEASURED``)."""
    print(f"MEASURED {name} = {value}")


def tre_at(T_est: Transform, T_true: Transform, pts: np.ndarray) -> np.ndarray:
    return np.linalg.norm(T_est.apply_to_points(pts) - T_true.apply_to_points(pts), axis=1)
