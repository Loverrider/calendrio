"""Trimmed point-to-plane ICP between triangle meshes (vertices, faces) in LPS mm.

``register_surfaces(fixed_mesh, moving_mesh)`` returns a ``Transform`` fixed -> moving (the usual convention). Internally
the MOVING surface is moved onto the FIXED one (normals come from the fixed/target mesh) and the result is inverted exactly.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from fdt_validation import percentile_report

from .transform import Transform, make_provenance


def sample_surface(vertices, faces, n: int, rng: np.random.Generator):
    """Area-weighted random points on a triangle mesh and their (face) unit normals."""
    v, f = np.asarray(vertices, float), np.asarray(faces, int)
    tri = v[f]
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = 0.5 * np.linalg.norm(cross, axis=1)
    normals = cross / np.maximum(2 * area, 1e-300)[:, None]
    ok = area > 0
    p = area[ok] / area[ok].sum()
    ids = np.flatnonzero(ok)[rng.choice(ok.sum(), size=n, p=p)]
    r1, r2 = rng.random(n), rng.random(n)
    s = np.sqrt(r1)
    pts = (1 - s)[:, None] * tri[ids, 0] + (s * (1 - r2))[:, None] * tri[ids, 1] + (s * r2)[:, None] * tri[ids, 2]
    return pts, normals[ids]


def vertex_normals(vertices, faces) -> np.ndarray:
    v, f = np.asarray(vertices, float), np.asarray(faces, int)
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    vn = np.zeros_like(v)
    for k in range(3):
        np.add.at(vn, f[:, k], fn)
    return vn / np.maximum(np.linalg.norm(vn, axis=1, keepdims=True), 1e-300)


@dataclass
class SurfaceRegistrationResult:
    transform: Transform  # fixed -> moving
    rmse_trimmed_mm: float
    rmse_all_mm: float
    residual_mm: dict  # percentile report (all source points -> fixed surface)
    iterations: int
    converged: bool
    stop_reason: str
    trim_fraction: float
    n_starts: int
    best_start: int
    start_rmse_mm: list
    verdict: str = "REVIEW"
    reasons: list = field(default_factory=list)
    seconds: float = 0.0

    def to_dict(self) -> dict:
        return {"transform": self.transform.summary(), "rmse_trimmed_mm": self.rmse_trimmed_mm, "rmse_all_mm": self.rmse_all_mm,
                "residual_mm": self.residual_mm, "iterations": self.iterations, "converged": self.converged,
                "stop_reason": self.stop_reason, "trim_fraction": self.trim_fraction, "n_starts": self.n_starts,
                "best_start": self.best_start, "start_rmse_mm": self.start_rmse_mm, "verdict": self.verdict,
                "reasons": self.reasons, "seconds": self.seconds}


def _rot_about(R: np.ndarray, c: np.ndarray) -> np.ndarray:
    M = np.eye(4)
    M[:3, :3] = R
    M[:3, 3] = c - R @ c
    return M


def _icp_single(src, tgt_pts, tgt_n, tree, G0, trim, max_iter, tol_rms, tol_step):
    """Returns G (4x4, source->target), trimmed rmse, iterations, converged, reason."""
    G = G0.copy()
    prev = np.inf
    calm = 0
    reason = "max_iterations"
    for it in range(1, max_iter + 1):
        s = src @ G[:3, :3].T + G[:3, 3]
        d, idx = tree.query(s, workers=2)
        k = max(6, int(np.ceil(trim * len(s))))
        keep = np.argpartition(d, k - 1)[:k]
        rms = float(np.sqrt(np.mean(d[keep] ** 2)))
        sk, q, n = s[keep], tgt_pts[idx[keep]], tgt_n[idx[keep]]
        c = sk.mean(0)
        A = np.hstack([np.cross(sk - c, n), n])
        b = -np.einsum("ij,ij->i", sk - q, n)
        x, *_ = np.linalg.lstsq(A, b, rcond=None)
        dR = Rotation.from_rotvec(x[:3]).as_matrix()
        dG = np.eye(4)
        dG[:3, :3] = dR
        dG[:3, 3] = c - dR @ c + x[3:]
        G = dG @ G
        step = max(np.linalg.norm(x[:3]) * 100.0, np.linalg.norm(x[3:]))  # rad*100mm ~ mm
        calm = calm + 1 if (abs(prev - rms) <= tol_rms * max(rms, 1e-9) and step < tol_step) else 0
        prev = rms
        if calm >= 2:
            reason = "converged"
            break
    s = src @ G[:3, :3].T + G[:3, 3]
    d, _ = tree.query(s, workers=2)
    k = max(6, int(np.ceil(trim * len(s))))
    rms = float(np.sqrt(np.mean(np.sort(d)[:k] ** 2)))
    return G, rms, it, reason == "converged", reason


def register_surfaces(fixed_vertices, fixed_faces, moving_vertices, moving_faces, *, initial: Optional[Transform] = None,
                      trim_fraction: float = 0.9, max_iterations: int = 100, tolerance: float = 1e-4,
                      step_tolerance_mm: float = 1e-3, n_source_points: int = 5000, n_target_points: int = 60_000,
                      multi_start: bool = True, max_starts: int = 10, accept_rms_mm: float = 1.0,
                      block_rms_mm: float = 5.0, seed: int = 0, inputs_sha256=None) -> SurfaceRegistrationResult:
    """Rigid trimmed point-to-plane ICP, deterministic (``seed``).

    ``initial``: fixed->moving starting transform (default: centroid alignment). With ``multi_start`` the search is repeated
    from up to ``max_starts`` initial rotations (identity, +-90 deg and 180 deg about each axis through the moving centroid) and
    the start with the smallest trimmed RMS wins. ``trim_fraction`` = fraction of source points (closest ones) used per
    iteration; the rest are treated as outliers (missing anatomy, artefacts).

    Verdict on the trimmed point-to-surface RMS: ``<= accept_rms_mm`` ACCEPT (also requires convergence), ``<= block_rms_mm``
    REVIEW, otherwise BLOCK. A high residual means the two shapes do not match under a rigid motion.
    """
    t0 = time.time()
    rng = np.random.default_rng(seed)
    fv, ff = np.asarray(fixed_vertices, float), np.asarray(fixed_faces, int)
    mv, mf = np.asarray(moving_vertices, float), np.asarray(moving_faces, int)
    tgt_pts, tgt_n = sample_surface(fv, ff, int(n_target_points), rng)
    tree = cKDTree(tgt_pts)
    src, _ = sample_surface(mv, mf, min(int(n_source_points), max(500, len(mv) * 4)), rng)
    cm = mv.mean(0)
    cf = fv.mean(0)
    # G maps moving -> fixed
    G_init = np.eye(4)
    if initial is not None:
        G_init = np.linalg.inv(initial.to_matrix())
    else:
        G_init[:3, 3] = cf - cm
    starts = [G_init]
    if multi_start:
        rots = [Rotation.from_euler(ax, ang, degrees=True).as_matrix() for ang in (90, -90, 180) for ax in "xyz"]
        for R in rots[: max(0, max_starts - 1)]:
            starts.append(G_init @ _rot_about(R, cm))
    if len(starts) > 1:  # cheap screening pass (subsampled source, few iterations), then refine the winner with the full budget
        sub = src[:: max(1, len(src) // 1500)]
        screen = [_icp_single(sub, tgt_pts, tgt_n, tree, G, trim_fraction, 30, tolerance, step_tolerance_mm) for G in starts]
        best = int(np.argmin([r[1] for r in screen]))
        r_best = _icp_single(src, tgt_pts, tgt_n, tree, screen[best][0], trim_fraction, max_iterations, tolerance, step_tolerance_mm)
        start_rms = [float(r[1]) for r in screen]
        G, rms_t, iters, conv, reason = r_best
    else:
        best = 0
        G, rms_t, iters, conv, reason = _icp_single(src, tgt_pts, tgt_n, tree, starts[0], trim_fraction, max_iterations, tolerance, step_tolerance_mm)
        start_rms = [rms_t]
    s_all = mv @ G[:3, :3].T + G[:3, 3]
    d_all, _ = tree.query(s_all)
    pr = percentile_report(d_all).to_dict()
    fwd = Transform.from_matrix(np.linalg.inv(G), kind="rigid", provenance=make_provenance(
        "icp_point_to_plane_trimmed", {"trim_fraction": trim_fraction, "max_iterations": max_iterations, "multi_start": multi_start,
                                       "n_source_points": len(src), "n_target_points": int(n_target_points), "seed": seed},
        inputs_sha256))
    res = SurfaceRegistrationResult(
        transform=fwd, rmse_trimmed_mm=rms_t, rmse_all_mm=float(np.sqrt(np.mean(d_all**2))), residual_mm=pr,
        iterations=iters, converged=conv, stop_reason=reason, trim_fraction=trim_fraction, n_starts=len(starts),
        best_start=best, start_rmse_mm=start_rms, seconds=time.time() - t0)
    reasons = []
    if rms_t > block_rms_mm:
        res.verdict = "BLOCK"
        reasons.append({"code": "SURFACE_RESIDUAL_HIGH", "severity": "BLOCK", "value": rms_t, "threshold": block_rms_mm,
                        "message": f"trimmed RMS {rms_t:.2f} mm > {block_rms_mm} mm: surfaces do not match under a rigid motion"})
    elif rms_t > accept_rms_mm or not conv:
        res.verdict = "REVIEW"
        if rms_t > accept_rms_mm:
            reasons.append({"code": "SURFACE_RESIDUAL_ELEVATED", "severity": "REVIEW", "value": rms_t, "threshold": accept_rms_mm,
                            "message": f"trimmed RMS {rms_t:.2f} mm > {accept_rms_mm} mm"})
        if not conv:
            reasons.append({"code": "ICP_NOT_CONVERGED", "severity": "REVIEW", "value": iters, "threshold": max_iterations,
                            "message": "ICP stopped at the iteration limit"})
    else:
        res.verdict = "ACCEPT"
    res.reasons = reasons
    fwd.provenance["qc"] = {"verdict": res.verdict, "reasons": [r["code"] for r in reasons]}
    return res


def surface_distance_per_vertex(vertices, target_vertices, target_faces, sampling_mm: Optional[float] = None,
                                seed: int = 0) -> np.ndarray:
    """Distance (mm) from every vertex to the TARGET surface (heat-map data). Dense sampling of the target
    (all vertices + area-weighted random points, spacing ``sampling_mm``, default = 1/200 of the bbox diagonal) + cKDTree, so
    the value over-estimates the true point-to-surface distance by at most about the sampling gap."""
    v = np.asarray(vertices, float)
    tv, tf = np.asarray(target_vertices, float), np.asarray(target_faces, int)
    if sampling_mm is None:
        sampling_mm = max(float(np.linalg.norm(np.ptp(tv, axis=0))) / 200.0, 1e-6)
    tri = tv[tf]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1).sum()
    n = int(min(max(area / sampling_mm**2, 1000), 1_500_000))
    pts, _ = sample_surface(tv, tf, n, np.random.default_rng(seed))
    d, _ = cKDTree(np.vstack([tv, pts])).query(v)
    return d
