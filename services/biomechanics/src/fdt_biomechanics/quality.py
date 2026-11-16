"""Tetrahedral mesh quality metrics."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

_SQRT2 = np.sqrt(2.0)
_REG_AR = 6.0 * np.sqrt(6.0)  # L_max * S_total / V for a regular tetrahedron


def signed_volumes(nodes: np.ndarray, tets: np.ndarray) -> np.ndarray:
    """Signed volume of each tet (positive = positively oriented)."""
    x = np.asarray(nodes, dtype=float)[np.asarray(tets)]
    e1, e2, e3 = x[:, 1] - x[:, 0], x[:, 2] - x[:, 0], x[:, 3] - x[:, 0]
    return np.einsum("ij,ij->i", e1, np.cross(e2, e3)) / 6.0


def _json_float(v: float):
    v = float(v)
    return v if np.isfinite(v) else None


@dataclass
class MeshQualityReport:
    n_tets: int
    n_inverted: int
    n_degenerate: int
    min_volume: float
    total_volume: float
    min_scaled_jacobian: float
    mean_scaled_jacobian: float
    max_aspect_ratio: float
    mean_aspect_ratio: float
    inverted_indices: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=int), repr=False)

    def to_dict(self) -> dict:
        return {
            "n_tets": int(self.n_tets),
            "n_inverted": int(self.n_inverted),
            "n_degenerate": int(self.n_degenerate),
            "min_volume": _json_float(self.min_volume),
            "total_volume": _json_float(self.total_volume),
            "min_scaled_jacobian": _json_float(self.min_scaled_jacobian),
            "mean_scaled_jacobian": _json_float(self.mean_scaled_jacobian),
            "max_aspect_ratio": _json_float(self.max_aspect_ratio),
            "mean_aspect_ratio": _json_float(self.mean_aspect_ratio),
        }


def check_mesh_quality(nodes: np.ndarray, tets: np.ndarray, degenerate_rel_tol: float = 1e-12) -> MeshQualityReport:
    """Quality report for a tet mesh.

    * signed volume = det[e1 e2 e3]/6; ``n_inverted`` counts V < 0 (strictly, beyond degeneracy).
    * scaled Jacobian (Verdict): min over the 4 corners of sqrt(2) det(e_i,e_j,e_k)/(|e_i||e_j||e_k|);
      1 for a regular tet, <= 0 for flat/inverted.
    * aspect ratio = L_max * (sum of face areas) / (6 sqrt(6) |V|); 1 for a regular tet, inf if V = 0.
    * degenerate: |V| < ``degenerate_rel_tol`` * L_max^3.
    """
    nodes = np.asarray(nodes, dtype=float)
    tets = np.asarray(tets)
    if len(tets) == 0:
        return MeshQualityReport(0, 0, 0, np.nan, 0.0, np.nan, np.nan, np.nan, np.nan)
    x = nodes[tets]  # (K,4,3)
    vol = signed_volumes(nodes, tets)
    # edges
    pairs = [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]
    elen = np.stack([np.linalg.norm(x[:, a] - x[:, b], axis=1) for a, b in pairs], axis=1)
    lmax = elen.max(axis=1)
    # face areas
    faces = [(1, 2, 3), (0, 2, 3), (0, 1, 3), (0, 1, 2)]
    area = np.zeros(len(tets))
    for a, b, c in faces:
        area += 0.5 * np.linalg.norm(np.cross(x[:, b] - x[:, a], x[:, c] - x[:, a]), axis=1)
    deg = np.abs(vol) < degenerate_rel_tol * lmax**3
    with np.errstate(divide="ignore", invalid="ignore"):
        aspect = np.where(deg, np.inf, lmax * area / (_REG_AR * np.abs(vol)))
    # scaled jacobian per corner
    sj = np.full(len(tets), np.inf)
    for c in range(4):
        others = [i for i in range(4) if i != c]
        # orientation-consistent corner ordering: for even permutations keep sign
        # tet orientation: corner c with cyclic order of the others (parity-corrected)
        o = others if c % 2 == 0 else [others[0], others[2], others[1]]
        e = [x[:, i] - x[:, c] for i in o]
        det = np.einsum("ij,ij->i", e[0], np.cross(e[1], e[2]))
        nrm = np.linalg.norm(e[0], axis=1) * np.linalg.norm(e[1], axis=1) * np.linalg.norm(e[2], axis=1)
        with np.errstate(divide="ignore", invalid="ignore"):
            sj = np.minimum(sj, np.where(nrm > 0, _SQRT2 * det / nrm, 0.0))
    inverted = (vol < 0) & ~deg
    return MeshQualityReport(
        n_tets=len(tets),
        n_inverted=int(inverted.sum()),
        n_degenerate=int(deg.sum()),
        min_volume=float(vol.min()),
        total_volume=float(vol.sum()),
        min_scaled_jacobian=float(sj.min()),
        mean_scaled_jacobian=float(sj.mean()),
        max_aspect_ratio=float(aspect.max()),
        mean_aspect_ratio=float(aspect[np.isfinite(aspect)].mean()) if np.isfinite(aspect).any() else float("inf"),
        inverted_indices=np.flatnonzero(inverted),
    )
