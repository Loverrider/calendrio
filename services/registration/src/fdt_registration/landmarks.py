"""Landmark registration: Kabsch (rigid), Umeyama (similarity), affine least squares; FRE, leave-one-out TRE and
detection of mislabelled / mirrored / left-right swapped landmark sets.

All fits return a ``Transform`` mapping FIXED points to MOVING points: ``moving ~ A fixed + t``.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np

from .errors import RegistrationError
from .transform import Transform, make_provenance

_MIN_POINTS = {"rigid": 3, "similarity": 3, "affine": 4}


def _prep(fixed, moving, weights=None):
    f = np.asarray(fixed, float).reshape(-1, 3)
    m = np.asarray(moving, float).reshape(-1, 3)
    if f.shape != m.shape:
        raise ValueError(f"landmark sets differ in shape: {f.shape} vs {m.shape}")
    w = np.ones(len(f)) if weights is None else np.asarray(weights, float).ravel()
    return f, m, w / w.sum()


def _kabsch(f, m, w, allow_reflection=False, scale=False):
    pf, pm = (w[:, None] * f).sum(0), (w[:, None] * m).sum(0)
    fc, mc = f - pf, m - pm
    H = (w[:, None] * fc).T @ mc  # 3x3 cross-covariance (fixed -> moving)
    U, S, Vt = np.linalg.svd(H)
    d = np.ones(3)
    if not allow_reflection and np.linalg.det(Vt.T @ U.T) < 0:
        d[-1] = -1.0
    R = Vt.T @ np.diag(d) @ U.T
    s = 1.0
    if scale:
        var_f = (w * (fc**2).sum(1)).sum()
        s = float((S * d).sum() / var_f) if var_f > 0 else 1.0
    t = pm - s * R @ pf
    return R, s, t


def fit_landmarks(fixed, moving, mode: str = "rigid", weights=None, inputs_sha256=None) -> Transform:
    """Least-squares fit ``moving ~ T(fixed)``. ``mode``: ``rigid`` (Kabsch), ``similarity`` (Umeyama), ``affine``."""
    f, m, w = _prep(fixed, moving, weights)
    if mode not in _MIN_POINTS:
        raise ValueError("mode must be rigid, similarity or affine")
    if len(f) < _MIN_POINTS[mode]:
        raise RegistrationError(f"{mode} landmark registration needs >= {_MIN_POINTS[mode]} points, got {len(f)}")
    prov = make_provenance(f"landmarks_{mode}", {"n_landmarks": len(f), "weighted": weights is not None}, inputs_sha256)
    if mode == "rigid":
        R, _, t = _kabsch(f, m, w)
        return Transform.rigid(R, t, provenance=prov)
    if mode == "similarity":
        R, s, t = _kabsch(f, m, w, scale=True)
        return Transform.similarity(s, R, t, provenance=prov)
    X = np.hstack([f, np.ones((len(f), 1))]) * np.sqrt(w)[:, None]
    sol, *_ = np.linalg.lstsq(X, m * np.sqrt(w)[:, None], rcond=None)
    return Transform.affine(sol[:3].T, sol[3], provenance=prov)


def fiducial_registration_error(transform: Transform, fixed, moving) -> dict:
    """FRE: residuals of the fitted landmarks themselves (optimistic by construction)."""
    f, m, _ = _prep(fixed, moving)
    e = np.linalg.norm(transform.apply_to_points(f) - m, axis=1)
    return {"per_landmark_mm": e, "rms_mm": float(np.sqrt(np.mean(e**2))), "mean_mm": float(e.mean()), "max_mm": float(e.max())}


def leave_one_out_tre(fixed, moving, mode: str = "rigid") -> dict:
    """Leave-one-out TRE: each landmark is predicted by a fit WITHOUT it. Needs ``min_points + 1`` landmarks.
    It is a (pessimistic-ish, noise-inflated) estimate of the error at an unseen target near the landmarks."""
    f, m, _ = _prep(fixed, moving)
    n = len(f)
    if n < _MIN_POINTS[mode] + 1:
        raise RegistrationError(f"leave-one-out needs >= {_MIN_POINTS[mode] + 1} landmarks for {mode}")
    err = np.empty(n)
    for i in range(n):
        keep = np.arange(n) != i
        T = fit_landmarks(f[keep], m[keep], mode)
        err[i] = np.linalg.norm(T.apply_to_points(f[i]) - m[i])
    return {"per_landmark_mm": err, "mean_mm": float(err.mean()), "rms_mm": float(np.sqrt(np.mean(err**2))),
            "max_mm": float(err.max())}


def _coplanar(f, tol=1e-6) -> bool:
    c = f - f.mean(0)
    s = np.linalg.svd(c, compute_uv=False)
    return s.size < 3 or s[-1] < tol * max(s[0], 1e-12)


@dataclass
class LandmarkCheck:
    n: int
    mode: str
    fre_rms_mm: float
    flags: list = field(default_factory=list)  # subset of OUTLIER, MIRRORED, SWAPPED_PAIRS, COPLANAR, TOO_FEW
    outlier_indices: list = field(default_factory=list)
    mirrored: Optional[dict] = None
    swapped_pairs: list = field(default_factory=list)
    details: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.flags

    def to_dict(self) -> dict:
        return {"n": self.n, "mode": self.mode, "fre_rms_mm": self.fre_rms_mm, "flags": self.flags, "ok": self.ok,
                "outlier_indices": self.outlier_indices, "mirrored": self.mirrored, "swapped_pairs": self.swapped_pairs,
                "details": self.details}


def check_landmark_set(fixed, moving, mode: str = "rigid", names: Optional[Sequence[str]] = None,
                       pairs: Optional[Sequence[tuple]] = None, fre_tol_mm: float = 2.0,
                       improvement_factor: float = 3.0) -> LandmarkCheck:
    """Detect inconsistent landmark sets. NOTHING is corrected silently: suggestions are only reported.

    * ``OUTLIER``: FRE of the full fit exceeds ``fre_tol_mm`` and removing one landmark drops the FRE by >= ``improvement_factor``.
    * ``MIRRORED``: the best *orthogonal* fit has determinant -1 (the moving set is a reflection of the fixed set, e.g. a
      left-right flipped image or digitisation) and fits ``improvement_factor`` times better than the proper fit.
      Needs >= 4 non-coplanar landmarks (a planar set is its own mirror image up to a rotation).
    * ``SWAPPED_PAIRS``: exchanging the moving labels of a pair (``pairs`` = list of index pairs, or inferred from ``names`` like
      ``X_L``/``X_R``, ``left_X``/``right_X``; with <= 14 landmarks and no pairs all pairs are tried) drops the FRE by
      >= ``improvement_factor`` while the original exceeds ``fre_tol_mm``.
    """
    f, m, w = _prep(fixed, moving)
    n = len(f)
    chk = LandmarkCheck(n=n, mode=mode, fre_rms_mm=float("nan"))
    if n < _MIN_POINTS[mode] + 1:
        chk.flags.append("TOO_FEW")
        return chk
    if _coplanar(f):
        chk.flags.append("COPLANAR")
    T = fit_landmarks(f, m, mode)
    fre = fiducial_registration_error(T, f, m)["rms_mm"]
    chk.fre_rms_mm = fre
    if fre <= fre_tol_mm:
        return chk
    # mirrored
    if n >= 4 and not _coplanar(f):
        R, _, t = _kabsch(f, m, w, allow_reflection=True)
        if np.linalg.det(R) < 0:
            e = np.linalg.norm(f @ R.T + t - m, axis=1)
            rms = float(np.sqrt(np.mean(e**2)))
            if rms <= fre_tol_mm and rms * improvement_factor <= fre:
                chk.flags.append("MIRRORED")
                chk.mirrored = {"improper_fit_rms_mm": rms, "proper_fit_rms_mm": fre,
                                "note": "moving landmarks are a reflection of the fixed ones; check left/right flip of the image or digitisation"}
    # swapped pairs
    if pairs is None and names is not None:
        pairs = _pairs_from_names(names)
    cand = list(pairs) if pairs is not None else (list(itertools.combinations(range(n), 2)) if n <= 14 else [])
    best = []
    for i, j in cand:
        mm = m.copy()
        mm[[i, j]] = mm[[j, i]]
        if n - 0 >= _MIN_POINTS[mode]:
            e = fiducial_registration_error(fit_landmarks(f, mm, mode), f, mm)["rms_mm"]
            if e <= fre_tol_mm and e * improvement_factor <= fre:
                best.append({"pair": [int(i), int(j)], "fre_rms_after_swap_mm": e})
    if best:
        best.sort(key=lambda d: d["fre_rms_after_swap_mm"])
        chk.flags.append("SWAPPED_PAIRS")
        chk.swapped_pairs = best[:3]
    # single outlier (only if neither explanation applies)
    if not chk.flags and n >= _MIN_POINTS[mode] + 2:
        res = []
        for i in range(n):
            keep = np.arange(n) != i
            Ti = fit_landmarks(f[keep], m[keep], mode)
            res.append(fiducial_registration_error(Ti, f[keep], m[keep])["rms_mm"])
        i = int(np.argmin(res))
        if res[i] * improvement_factor <= fre:
            chk.flags.append("OUTLIER")
            chk.outlier_indices = [i]
            chk.details["fre_without_outlier_mm"] = float(res[i])
    if not chk.flags:
        chk.details["note"] = f"FRE {fre:.2f} mm exceeds tolerance {fre_tol_mm} mm without a single identifiable cause"
        chk.flags.append("INCONSISTENT")
    return chk


def _pairs_from_names(names: Sequence[str]) -> list:
    out = []
    idx = {n: i for i, n in enumerate(names)}
    for n, i in idx.items():
        low = n.lower()
        for a, b in (("_l", "_r"), ("left_", "right_"), ("_left", "_right"), ("l_", "r_")):
            if low.endswith(a) or low.startswith(a):
                cand = low.replace(a, b, 1)
                for n2, j in idx.items():
                    if n2.lower() == cand and i < j:
                        out.append((i, j))
    return sorted(set(out))
