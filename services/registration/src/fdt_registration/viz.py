"""Error-visualisation data: arrays with geometry (no plotting dependency)."""
from __future__ import annotations

import numpy as np

from .geometry import GridSpec, Volume, as_volume
from .surface import surface_distance_per_vertex  # noqa: F401  (re-export: per-vertex distance heat-map data)
from .transform import Transform


def checkerboard(fixed, moved, tiles: int = 8) -> Volume:
    """Alternate blocks (``tiles`` per axis) of two volumes on the same grid. Each is robustly rescaled to [0, 1] (p1..p99)
    first so that different modalities are comparable on screen."""
    f, m = as_volume(fixed), as_volume(moved)
    if f.array.shape != m.array.shape:
        raise ValueError("volumes must share the grid (resample first)")
    sc = lambda a: np.clip((a - np.percentile(a, 1)) / max(np.percentile(a, 99) - np.percentile(a, 1), 1e-9), 0, 1).astype(np.float32)
    nz, ny, nx = f.array.shape
    iz, iy, ix = np.meshgrid(np.arange(nz) * tiles // nz, np.arange(ny) * tiles // ny, np.arange(nx) * tiles // nx, indexing="ij")
    sel = (iz + iy + ix) % 2 == 0
    return Volume.like(f.grid, np.where(sel, sc(f.array), sc(m.array)), name="checkerboard")


def absolute_difference(fixed, moved, normalise: bool = True) -> Volume:
    """|fixed - moved|; with ``normalise`` both are z-scored first (meaningful for monomodal pairs only)."""
    f, m = as_volume(fixed).array.astype(np.float32), as_volume(moved).array.astype(np.float32)
    if normalise:
        f, m = (f - f.mean()) / max(f.std(), 1e-9), (m - m.mean()) / max(m.std(), 1e-9)
    return Volume.like(as_volume(fixed).grid, np.abs(f - m), name="absdiff")


def jacobian_volume(transform: Transform, grid) -> Volume:
    """Jacobian determinant map of the fixed -> moving mapping on ``grid`` (volume change; <= 0 = folding)."""
    from .qc import local_deformation

    g = GridSpec.from_any(grid)
    ld = local_deformation(transform.to_displacement_field(g), None, want_bending=False)
    return Volume.like(g, ld["det"], name="jacobian_det")
