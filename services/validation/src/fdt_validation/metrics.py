"""Validation metrics: overlap, surface distance, landmark error, calibration.

Conventions
* Masks are binary arrays indexed [z,y,x]; ``spacing`` is (x,y,z) in mm (the ARCHITECTURE convention).
* Voxel-based surface distances are measured between surface *voxel centres* (a mask voxel with at least one
  background 6-neighbour; voxels on the array border count as surface). They carry a discretisation error of
  up to about one voxel; they are not sub-voxel accurate.
* Edge cases (defined and tested): both masks empty -> dice = jaccard = 1.0 and all distances 0.0;
  exactly one empty -> dice = jaccard = 0.0 and all distances = inf.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree


def _f(v):
    v = float(v)
    return v if np.isfinite(v) else None


def _as_mask(a):
    a = np.asarray(a)
    return a.astype(bool)


def _check_same(a, b):
    if a.shape != b.shape:
        raise ValueError(f"mask shapes differ: {a.shape} vs {b.shape}")


# ---------------------------------------------------------------------------------------------- overlap
def dice(a, b) -> float:
    a, b = _as_mask(a), _as_mask(b)
    _check_same(a, b)
    sa, sb = a.sum(), b.sum()
    if sa == 0 and sb == 0:
        return 1.0
    return float(2.0 * np.logical_and(a, b).sum() / (sa + sb))


def jaccard(a, b) -> float:
    a, b = _as_mask(a), _as_mask(b)
    _check_same(a, b)
    u = np.logical_or(a, b).sum()
    if u == 0:
        return 1.0
    return float(np.logical_and(a, b).sum() / u)


def volume_mm3(mask, spacing) -> float:
    return float(_as_mask(mask).sum() * np.prod(np.asarray(spacing, float)))


@dataclass
class VolumeDifference:
    volume_a_mm3: float
    volume_b_mm3: float
    signed_diff_mm3: float  # a - b
    abs_diff_mm3: float
    relative_diff: Optional[float]  # (a - b) / b; None when b is empty

    def to_dict(self) -> dict:
        return {k: _f(v) if v is not None else None for k, v in self.__dict__.items()}


def volume_difference(a, b, spacing) -> VolumeDifference:
    va, vb = volume_mm3(a, spacing), volume_mm3(b, spacing)
    rel = (va - vb) / vb if vb > 0 else None
    return VolumeDifference(va, vb, va - vb, abs(va - vb), rel)


# ---------------------------------------------------------------------------------------- surface distances
def _surface(mask: np.ndarray) -> np.ndarray:
    er = ndimage.binary_erosion(mask, structure=ndimage.generate_binary_structure(3, 1), border_value=0)
    return mask & ~er


def _directed(a, b, spacing) -> np.ndarray:
    """Distances (mm) from each surface voxel of a to the nearest surface voxel of b."""
    sa, sb = _surface(a), _surface(b)
    samp = tuple(np.asarray(spacing, float)[::-1])  # (z,y,x)
    dt = ndimage.distance_transform_edt(~sb, sampling=samp)
    return dt[sa]


def _both_directed(a, b, spacing):
    a, b = _as_mask(a), _as_mask(b)
    _check_same(a, b)
    if not (a.any() or b.any()):
        return np.zeros(1), np.zeros(1)
    if not (a.any() and b.any()):
        return np.array([np.inf]), np.array([np.inf])
    return _directed(a, b, spacing), _directed(b, a, spacing)


def hd95(a, b, spacing=(1.0, 1.0, 1.0)) -> float:
    """Symmetric 95th-percentile Hausdorff distance (mm): percentile of the pooled directed distances."""
    d1, d2 = _both_directed(a, b, spacing)
    if np.isinf(d1).any() or np.isinf(d2).any():
        return float("inf")
    return float(np.percentile(np.concatenate([d1, d2]), 95))


def hausdorff(a, b, spacing=(1.0, 1.0, 1.0)) -> float:
    d1, d2 = _both_directed(a, b, spacing)
    return float(max(d1.max(), d2.max()))


def average_symmetric_surface_distance(a, b, spacing=(1.0, 1.0, 1.0)) -> float:
    d1, d2 = _both_directed(a, b, spacing)
    if np.isinf(d1).any() or np.isinf(d2).any():
        return float("inf")
    return float(np.concatenate([d1, d2]).mean())


# ------------------------------------------------------------------------------------------- percentiles
@dataclass
class PercentileReport:
    n: int
    mean: float
    median: float
    p90: float
    p95: float
    p99: float
    max: float
    worst_indices: list
    worst_values: list

    def to_dict(self) -> dict:
        return {
            "n": self.n, "mean": _f(self.mean), "median": _f(self.median), "p90": _f(self.p90), "p95": _f(self.p95),
            "p99": _f(self.p99), "max": _f(self.max), "worst_indices": list(self.worst_indices),
            "worst_values": [_f(v) for v in self.worst_values],
        }


def percentile_report(errors, worst_k: int = 5) -> PercentileReport:
    """mean/median/p90/p95/p99/max and the indices of the ``worst_k`` largest errors (descending).
    Empty input -> n = 0 and NaN statistics (None in ``to_dict``). NaN entries are rejected."""
    e = np.asarray(errors, dtype=float).ravel()
    if np.isnan(e).any():
        raise ValueError("errors contain NaN")
    if e.size == 0:
        nan = float("nan")
        return PercentileReport(0, nan, nan, nan, nan, nan, nan, [], [])
    k = min(int(worst_k), e.size)
    order = np.argsort(-e, kind="stable")[:k]
    return PercentileReport(
        e.size, float(e.mean()), float(np.median(e)), *[float(np.percentile(e, q)) for q in (90, 95, 99)],
        float(e.max()), [int(i) for i in order], [float(e[i]) for i in order],
    )


# ----------------------------------------------------------------------------------------- mesh surfaces
def _sample_surface(v, f, spacing_mm: float, rng: np.random.Generator) -> np.ndarray:
    """Vertices plus area-weighted random points so that the typical gap is <= ``spacing_mm``."""
    tri = v[f]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    n = int(np.ceil(area.sum() / spacing_mm**2 * 2.0))
    n = max(n, 1000)
    n = min(n, 2_000_000)
    pick = rng.choice(len(f), size=n, p=area / area.sum()) if area.sum() > 0 else np.zeros(n, dtype=int)
    r1, r2 = rng.random(n), rng.random(n)
    s = np.sqrt(r1)
    w0, w1, w2 = 1 - s, s * (1 - r2), s * r2
    pts = w0[:, None] * tri[pick, 0] + w1[:, None] * tri[pick, 1] + w2[:, None] * tri[pick, 2]
    return np.concatenate([v, pts], axis=0)


@dataclass
class DistanceStats:
    mean: float
    rms: float
    median: float
    p95: float
    max: float

    def to_dict(self):
        return {k: _f(v) for k, v in self.__dict__.items()}


def _stats(d) -> DistanceStats:
    return DistanceStats(float(d.mean()), float(np.sqrt(np.mean(d**2))), float(np.median(d)),
                         float(np.percentile(d, 95)), float(d.max()))


@dataclass
class SurfaceDistanceReport:
    a_to_b: DistanceStats
    b_to_a: DistanceStats
    symmetric_mean: float
    symmetric_rms: float
    hausdorff: float
    hd95: float
    vertex_distances_a: np.ndarray = field(repr=False)  # a-vertex -> surface b
    vertex_distances_b: np.ndarray = field(repr=False)
    method: str = ""
    sampling_resolution_mm: float = 0.0

    def to_dict(self) -> dict:
        return {
            "a_to_b": self.a_to_b.to_dict(), "b_to_a": self.b_to_a.to_dict(),
            "symmetric_mean": _f(self.symmetric_mean), "symmetric_rms": _f(self.symmetric_rms),
            "hausdorff": _f(self.hausdorff), "hd95": _f(self.hd95), "method": self.method,
            "sampling_resolution_mm": _f(self.sampling_resolution_mm),
        }


def surface_distances(vertices_a, faces_a, vertices_b, faces_b, sampling_mm: Optional[float] = None,
                      seed: int = 0) -> SurfaceDistanceReport:
    """Point-to-surface distances in both directions between two triangle meshes (same units, e.g. mm).

    Method: points on surface A (all vertices + area-weighted random samples) are matched to a dense
    sampling of surface B (vertices + random samples) with a cKDTree, and vice versa. The reported
    distance therefore OVER-estimates the true point-to-surface distance by at most about the sampling gap
    (``sampling_resolution_mm``, default = 1/150 of the larger bounding-box diagonal). Not exact.
    """
    va, fa = np.asarray(vertices_a, float), np.asarray(faces_a, int)
    vb, fb = np.asarray(vertices_b, float), np.asarray(faces_b, int)
    if len(va) == 0 or len(vb) == 0 or len(fa) == 0 or len(fb) == 0:
        raise ValueError("both meshes need vertices and faces")
    if sampling_mm is None:
        diag = max(np.linalg.norm(np.ptp(va, axis=0)), np.linalg.norm(np.ptp(vb, axis=0)))
        sampling_mm = max(diag / 150.0, 1e-9)
    rng = np.random.default_rng(seed)
    pa, pb = _sample_surface(va, fa, sampling_mm, rng), _sample_surface(vb, fb, sampling_mm, rng)
    ta, tb = cKDTree(pa), cKDTree(pb)
    d_ab_s, _ = tb.query(pa)
    d_ba_s, _ = ta.query(pb)
    d_ab_v, _ = tb.query(va)
    d_ba_v, _ = ta.query(vb)
    both = np.concatenate([d_ab_s, d_ba_s])
    return SurfaceDistanceReport(
        a_to_b=_stats(d_ab_s), b_to_a=_stats(d_ba_s), symmetric_mean=float(both.mean()),
        symmetric_rms=float(np.sqrt(np.mean(both**2))), hausdorff=float(both.max()), hd95=float(np.percentile(both, 95)),
        vertex_distances_a=d_ab_v, vertex_distances_b=d_ba_v, method="dense sampling + cKDTree",
        sampling_resolution_mm=float(sampling_mm),
    )


def regional_surface_error(errors, region_ids, region_names: Optional[dict] = None, worst_k: int = 3) -> dict:
    """Group per-vertex ``errors`` by ``region_ids`` -> {region: PercentileReport.to_dict() + 'name'}."""
    e = np.asarray(errors, float).ravel()
    r = np.asarray(region_ids).ravel()
    if e.shape != r.shape:
        raise ValueError(f"errors {e.shape} and region_ids {r.shape} must have the same length")
    out = {}
    for rid in np.unique(r):
        sel = np.flatnonzero(r == rid)
        rep = percentile_report(e[sel], worst_k).to_dict()
        rep["worst_indices"] = [int(sel[i]) for i in rep["worst_indices"]]  # indices into the full array
        rep["name"] = (region_names or {}).get(rid.item() if hasattr(rid, "item") else rid)
        out[rid.item() if hasattr(rid, "item") else rid] = rep
    return out


# ------------------------------------------------------------------------------------------- landmarks / TRE
@dataclass
class TREResult:
    errors: np.ndarray
    mean: float
    rms: float
    max: float
    n: int

    def to_dict(self):
        return {"n": self.n, "mean": _f(self.mean), "rms": _f(self.rms), "max": _f(self.max),
                "errors": [_f(x) for x in self.errors]}


def target_registration_error(fixed_pts, moved_pts, transform=None) -> TREResult:
    """Euclidean distance between ``fixed_pts`` and ``moved_pts`` (after applying the optional 4x4
    ``transform`` to ``moved_pts``). Points are corresponding rows."""
    p = np.asarray(fixed_pts, float).reshape(-1, 3)
    q = np.asarray(moved_pts, float).reshape(-1, 3)
    if p.shape != q.shape:
        raise ValueError(f"point sets differ in shape: {p.shape} vs {q.shape}")
    if transform is not None:
        T = np.asarray(transform, float)
        if T.shape != (4, 4):
            raise ValueError("transform must be 4x4")
        q = q @ T[:3, :3].T + T[:3, 3]
    e = np.linalg.norm(p - q, axis=1)
    if e.size == 0:
        nan = float("nan")
        return TREResult(e, nan, nan, nan, 0)
    return TREResult(e, float(e.mean()), float(np.sqrt(np.mean(e**2))), float(e.max()), int(e.size))


@dataclass
class LandmarkErrorReport:
    per_landmark: dict
    mean: float
    p95: float
    worst_name: Optional[str]
    worst_error: float
    missing_in_pred: list
    missing_in_truth: list
    n: int

    def to_dict(self):
        return {
            "per_landmark": {k: _f(v) for k, v in self.per_landmark.items()}, "mean": _f(self.mean), "p95": _f(self.p95),
            "worst": {"name": self.worst_name, "error": _f(self.worst_error)},
            "missing_in_pred": self.missing_in_pred, "missing_in_truth": self.missing_in_truth, "n": self.n,
        }


def landmark_errors(pred: dict, truth: dict) -> LandmarkErrorReport:
    """Per-landmark Euclidean error for names present in both dicts (name -> (x,y,z)); reports missing names."""
    common = [k for k in truth if k in pred]
    per = {k: float(np.linalg.norm(np.asarray(pred[k], float) - np.asarray(truth[k], float))) for k in common}
    miss_p = [k for k in truth if k not in pred]
    miss_t = [k for k in pred if k not in truth]
    if not per:
        nan = float("nan")
        return LandmarkErrorReport(per, nan, nan, None, nan, miss_p, miss_t, 0)
    v = np.array(list(per.values()))
    w = max(per, key=per.get)
    return LandmarkErrorReport(per, float(v.mean()), float(np.percentile(v, 95)), w, per[w], miss_p, miss_t, len(per))


# ------------------------------------------------------------------------------------------- calibration
@dataclass
class CoverageReport:
    n: int
    coverage: float
    n_inside: int
    n_below: int
    n_above: int
    mean_width: float

    def to_dict(self):
        return {"n": self.n, "coverage": _f(self.coverage), "n_inside": self.n_inside, "n_below": self.n_below,
                "n_above": self.n_above, "mean_width": _f(self.mean_width)}


def interval_coverage(truth, lower, upper) -> CoverageReport:
    """Fraction of ``truth`` values inside [lower, upper] (inclusive). For a nominal 90% interval the coverage
    should be ~0.9. Raises ValueError if shapes differ, any bound is NaN, or lower > upper somewhere."""
    t, lo, hi = (np.asarray(x, float).ravel() for x in (truth, lower, upper))
    if not (t.shape == lo.shape == hi.shape):
        raise ValueError("truth, lower and upper must have the same length")
    if np.isnan(t).any() or np.isnan(lo).any() or np.isnan(hi).any():
        raise ValueError("NaN in truth/lower/upper")
    if (lo > hi).any():
        raise ValueError("lower bound exceeds upper bound")
    if t.size == 0:
        return CoverageReport(0, float("nan"), 0, 0, 0, float("nan"))
    below, above = t < lo, t > hi
    inside = ~(below | above)
    return CoverageReport(int(t.size), float(inside.mean()), int(inside.sum()), int(below.sum()), int(above.sum()),
                          float((hi - lo).mean()))
