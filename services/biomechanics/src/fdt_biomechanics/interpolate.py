"""Point location and displacement interpolation on a P1 tetrahedral mesh."""
from __future__ import annotations

from typing import Optional

import numpy as np
from scipy.spatial import cKDTree

from .mesh import TetMesh


def _bary(mesh_nodes, tets, tet_idx, pts):
    X = mesh_nodes[tets[tet_idx]]  # (P,4,3)
    T = (X[:, 1:] - X[:, :1]).transpose(0, 2, 1)
    rhs = pts - X[:, 0]
    l123 = np.linalg.solve(T, rhs[:, :, None])[:, :, 0]
    return np.concatenate([1.0 - l123.sum(axis=1, keepdims=True), l123], axis=1)


def locate_points(mesh: TetMesh, points: np.ndarray, k: int = 24, tol: float = 1e-9):
    """Return (tet index (P,) or -1, barycentric coords (P,4)). Candidates: k nearest tet centroids
    (cKDTree), accepted when all barycentric coordinates >= -tol; retried once with 4k candidates."""
    pts = np.asarray(points, dtype=float).reshape(-1, 3)
    nodes, tets = mesh.nodes, mesh.tets
    cent = nodes[tets].mean(axis=1)
    tree = cKDTree(cent)
    tet_idx = -np.ones(len(pts), dtype=np.int64)
    bary = np.zeros((len(pts), 4))
    todo = np.arange(len(pts))
    for kk in (min(k, len(tets)), min(4 * k, len(tets))):
        if len(todo) == 0:
            break
        _, cand = tree.query(pts[todo], k=kk)
        cand = cand.reshape(len(todo), -1)
        found = np.zeros(len(todo), dtype=bool)
        for j in range(cand.shape[1]):
            sel = np.flatnonzero(~found)
            if len(sel) == 0:
                break
            ti = cand[sel, j]
            b = _bary(nodes, tets, ti, pts[todo[sel]])
            ok = b.min(axis=1) >= -tol
            idx = sel[ok]
            tet_idx[todo[idx]] = ti[ok]
            bary[todo[idx]] = b[ok]
            found[idx] = True
        todo = todo[~found]
    return tet_idx, bary


def interpolate_displacement(
    mesh: TetMesh,
    displacement: np.ndarray,
    points: np.ndarray,
    max_snap_mm: Optional[float] = None,
):
    """Interpolate a nodal displacement field at ``points`` (P,3) (LPS mm).

    Returns ``(disp (P,3), valid_mask (P,))``. Points inside a tet use exact P1 interpolation. Points
    outside the mesh take the displacement of the nearest *surface node* if it lies within
    ``max_snap_mm`` (default 1.5 x mean tet edge length); ``valid_mask`` is True for both inside and
    snapped points. Otherwise ``valid_mask`` is False and the displacement is zero.
    Use ``locate_points`` to distinguish inside from snapped points.
    """
    pts = np.asarray(points, dtype=float).reshape(-1, 3)
    d = np.asarray(displacement, dtype=float)
    if max_snap_mm is None:
        max_snap_mm = 1.5 * mesh.mean_edge_mm
    out = np.zeros((len(pts), 3))
    valid = np.zeros(len(pts), dtype=bool)
    ti, b = locate_points(mesh, pts)
    inside = ti >= 0
    if inside.any():
        out[inside] = np.einsum("pa,pak->pk", b[inside], d[mesh.tets[ti[inside]]])
        valid[inside] = True
    if (~inside).any():
        snodes = mesh.boundary_nodes()
        tree = cKDTree(mesh.nodes[snodes])
        dist, j = tree.query(pts[~inside])
        near = dist <= max_snap_mm
        idx = np.flatnonzero(~inside)[near]
        out[idx] = d[snodes[j[near]]]
        valid[idx] = True
    return out, valid
