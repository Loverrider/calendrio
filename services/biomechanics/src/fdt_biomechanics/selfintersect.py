"""Self-intersection detection for (deformed) triangle surfaces.

Broad phase: uniform spatial hash of triangle bounding boxes (cell = mean bbox extent, vectorised sort-based pair
generation). Narrow phase: exact segment-triangle tests (Moeller-Trumbore, edges of A against B and edges of B
against A, which covers every non-coplanar intersection; coplanar pairs use in-plane vertex-in-triangle and
edge-edge tests). Triangles sharing a vertex with each other are skipped (adjacent faces), so only genuine
crossings between non-adjacent faces are reported. This never misses a proper crossing of two triangles that do
not share a vertex (up to the floating-point tolerance ``tol``); cost is ~O(n + candidate pairs).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np


@dataclass
class SelfIntersectionReport:
    pairs: np.ndarray  # (m,2) face index pairs that intersect
    n_faces: int
    n_candidate_pairs: int
    time_s: float
    cell_size: float = 0.0

    @property
    def n_intersections(self) -> int:
        return int(len(self.pairs))

    @property
    def has_intersections(self) -> bool:
        return self.n_intersections > 0

    def __bool__(self):
        return self.has_intersections


def _seg_tri(p0, p1, a, b, c, tol):
    """Segments p0->p1 against triangles (a,b,c) (all (m,3)); returns (hit, coplanar)."""
    d = p1 - p0
    e1, e2 = b - a, c - a
    h = np.cross(d, e2)
    det = np.einsum("ij,ij->i", e1, h)
    scale = np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1) * np.linalg.norm(d, axis=1)
    cop = np.abs(det) <= 1e-12 * np.maximum(scale, 1e-300)
    inv = 1.0 / np.where(cop, 1.0, det)
    s = p0 - a
    u = inv * np.einsum("ij,ij->i", s, h)
    q = np.cross(s, e1)
    v = inv * np.einsum("ij,ij->i", d, q)
    t = inv * np.einsum("ij,ij->i", e2, q)
    hit = (~cop) & (u >= -tol) & (v >= -tol) & (u + v <= 1 + tol) & (t >= -tol) & (t <= 1 + tol)
    return hit, cop


def _coplanar_overlap(A, B, tol):
    """A,B (m,3,3) coplanar triangles: any vertex of one inside the other, or any edge pair crossing."""
    n = np.cross(A[:, 1] - A[:, 0], A[:, 2] - A[:, 0])
    out = np.zeros(len(A), bool)

    def inside(P, T):
        # barycentric test in the plane of T
        v0, v1, v2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0], P - T[:, 0]
        d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
        d20, d21 = (v2 * v0).sum(1), (v2 * v1).sum(1)
        den = np.maximum(d00 * d11 - d01 * d01, 1e-300)
        u = (d11 * d20 - d01 * d21) / den
        w = (d00 * d21 - d01 * d20) / den
        return (u >= -tol) & (w >= -tol) & (u + w <= 1 + tol)

    for i in range(3):
        out |= inside(A[:, i], B) | inside(B[:, i], A)
    # edge-edge crossing in 3D (coplanar): closest points of two segments
    for i in range(3):
        for j in range(3):
            p, p2 = A[:, i], A[:, (i + 1) % 3]
            q, q2 = B[:, j], B[:, (j + 1) % 3]
            d1, d2, r = p2 - p, q2 - q, p - q
            a, e, f = (d1 * d1).sum(1), (d2 * d2).sum(1), (d2 * r).sum(1)
            b, c = (d1 * d2).sum(1), (d1 * r).sum(1)
            den = a * e - b * b
            s = np.clip(np.where(den > 1e-300, (b * f - c * e) / np.where(den > 1e-300, den, 1), 0.0), 0, 1)
            t = np.clip((b * s + f) / np.maximum(e, 1e-300), 0, 1)
            s = np.clip((b * t - c) / np.maximum(a, 1e-300), 0, 1)
            dist = np.linalg.norm((p + s[:, None] * d1) - (q + t[:, None] * d2), axis=1)
            out |= dist <= tol * np.maximum(np.sqrt(a), 1e-300)
    return out


def detect_self_intersections(vertices: np.ndarray, faces: np.ndarray, tol: float = 1e-9,
                              max_pairs: int = 50_000_000) -> SelfIntersectionReport:
    """Find intersecting, non-adjacent triangle pairs of a surface (e.g. a deformed boundary mesh).

    Returns a ``SelfIntersectionReport`` (``.pairs``, ``.n_intersections``, ``.has_intersections``, cost info)."""
    t0 = time.perf_counter()
    V = np.asarray(vertices, float)
    Fc = np.asarray(faces, dtype=np.int64)
    nF = len(Fc)
    T = V[Fc]  # (nF,3,3)
    lo, hi = T.min(axis=1), T.max(axis=1)
    ext = (hi - lo).max(axis=1)
    cell = float(max(np.mean(ext), 1e-12))
    ilo = np.floor((lo - lo.min(axis=0)) / cell).astype(np.int64)
    ihi = np.floor((hi - lo.min(axis=0)) / cell).astype(np.int64)
    dims = ihi.max(axis=0) + 2
    span = ihi - ilo + 1
    # expand each triangle into the cells its bbox covers
    ncell = span.prod(axis=1)
    tri_rep = np.repeat(np.arange(nF), ncell)
    local = np.arange(ncell.sum()) - np.repeat(np.cumsum(ncell) - ncell, ncell)
    sx, sy = span[tri_rep, 0], span[tri_rep, 1]
    cx = ilo[tri_rep, 0] + local % sx
    cy = ilo[tri_rep, 1] + (local // sx) % sy
    cz = ilo[tri_rep, 2] + local // (sx * sy)
    key = (cx * dims[1] + cy) * dims[2] + cz
    order = np.argsort(key, kind="stable")
    key, tri_rep = key[order], tri_rep[order]
    start = np.flatnonzero(np.r_[True, key[1:] != key[:-1]])
    end = np.r_[start[1:], len(key)]
    sizes = end - start
    pa, pb = [], []
    for s, e, m in zip(start[sizes > 1], end[sizes > 1], sizes[sizes > 1]):
        t = tri_rep[s:e]
        i, j = np.triu_indices(m, 1)
        pa.append(t[i])
        pb.append(t[j])
    if pa:
        a = np.concatenate(pa)
        b = np.concatenate(pb)
        k = np.unique(np.stack([np.minimum(a, b), np.maximum(a, b)], 1), axis=0)
    else:
        k = np.zeros((0, 2), np.int64)
    if len(k) > max_pairs:
        raise MemoryError(f"too many candidate pairs ({len(k)})")
    # bbox overlap, drop adjacent faces
    ok = np.all((lo[k[:, 0]] <= hi[k[:, 1]] + tol) & (lo[k[:, 1]] <= hi[k[:, 0]] + tol), axis=1)
    k = k[ok]
    fa, fb = Fc[k[:, 0]], Fc[k[:, 1]]
    share = (fa[:, :, None] == fb[:, None, :]).any(axis=(1, 2))
    k = k[~share]
    n_cand = len(k)
    hit = np.zeros(n_cand, bool)
    cop_any = np.zeros(n_cand, bool)
    A, B = T[k[:, 0]], T[k[:, 1]]
    for i in range(3):
        h1, c1 = _seg_tri(A[:, i], A[:, (i + 1) % 3], B[:, 0], B[:, 1], B[:, 2], tol)
        h2, c2 = _seg_tri(B[:, i], B[:, (i + 1) % 3], A[:, 0], A[:, 1], A[:, 2], tol)
        hit |= h1 | h2
        cop_any |= c1 & c2
    # fully coplanar pairs (all edges parallel to the other plane)
    cop = np.zeros(n_cand, bool)
    nA = np.cross(A[:, 1] - A[:, 0], A[:, 2] - A[:, 0])
    dist = np.abs(np.einsum("ij,ikj->ik", nA, B - A[:, :1])).max(axis=1)
    cop = dist <= 1e-12 * np.maximum(np.einsum("ij,ij->i", nA, nA) ** 0.5 * ext[k[:, 0]], 1e-300)
    if cop.any():
        hit[cop] = _coplanar_overlap(A[cop], B[cop], tol)
    return SelfIntersectionReport(pairs=k[hit], n_faces=nF, n_candidate_pairs=n_cand, time_s=time.perf_counter() - t0,
                                  cell_size=cell)
