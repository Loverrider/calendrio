"""Registration quality control and gated application.

``assess_registration`` produces a ``RegistrationReport`` with a machine-readable verdict ``ACCEPT | REVIEW | BLOCK``.
``apply_checked`` / ``resample_checked`` / ``fuse`` refuse (``RegistrationBlockedError``) on BLOCK unless an
``override_reason`` is supplied, which is then recorded in the provenance. A bad registration is never "fixed" by warping bone.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np
import SimpleITK as sitk
from scipy import ndimage

from fdt_validation import dice as _dice
from fdt_validation import percentile_report, surface_distances, target_registration_error

from .apply import resample_volume
from .errors import RegistrationBlockedError, RegistrationError
from .geometry import GridSpec, Volume, as_volume
from .transform import DisplacementField, Transform, make_provenance

VERDICT_RANK = {"ACCEPT": 0, "REVIEW": 1, "BLOCK": 2}
SEV_RANK = {"INFO": 0, "REVIEW": 1, "BLOCK": 2}


@dataclass
class QCThresholds:
    """Default thresholds; the rationale for each value is in docs/modules/registration.md (none is clinically validated)."""

    sv_tol: float = 0.02                  # rigid anatomy: singular values of the linear part within 1 +- 0.02 (else BLOCK)
    sv_review_fraction: float = 0.5       # ... REVIEW beyond 0.5 * sv_tol
    allowed_scale_review: tuple = (0.85, 1.15)   # when scaling is allowed / non-rigid-anatomy linear transforms
    allowed_scale_block: tuple = (0.6, 1.6)
    rotation_review_deg: float = 25.0
    rotation_block_deg: float = 60.0
    overlap_review: float = 0.5           # fraction of the fixed grid that maps inside the moving volume
    overlap_block: float = 0.1
    max_displacement_review_mm: float = 30.0   # deformable: max |u - rigid part|; see _residual_displacement
    max_displacement_block_mm: float = 80.0
    folding_review_fraction: float = 0.0       # any det <= 0 voxel -> REVIEW
    folding_block_fraction: float = 1e-4       # more than 0.01 % of voxels -> BLOCK
    jac_min_review: float = 0.25
    jac_max_review: float = 4.0
    bone_stretch_tol: float = 0.03        # principal stretches inside the bone mask within 1 +- 0.03
    bone_fraction_review: float = 0.02
    bone_fraction_block: float = 0.10
    dice_review: float = 0.80             # foreground overlap after registration
    min_similarity_gain: float = 0.02     # NMI(after) - mean NMI(shifted-moving null)
    tre_review_mm: float = 2.0
    tre_block_mm: float = 5.0
    surface_review_mm: float = 1.0        # symmetric RMS surface distance
    surface_block_mm: float = 5.0

    def to_dict(self) -> dict:
        return {k: (list(v) if isinstance(v, tuple) else v) for k, v in self.__dict__.items()}


@dataclass
class RegistrationReport:
    verdict: str
    reasons: list
    sections: dict
    thresholds: dict
    transform_digest: str
    transform_summary: dict = field(default_factory=dict)

    @property
    def blocked(self) -> bool:
        return self.verdict == "BLOCK"

    @property
    def reason_codes(self) -> list:
        return [r["code"] for r in self.reasons if r["severity"] != "INFO"]

    def to_dict(self) -> dict:
        return {"verdict": self.verdict, "reasons": self.reasons, "reason_codes": self.reason_codes, "sections": self.sections,
                "thresholds": self.thresholds, "transform_digest": self.transform_digest, "transform": self.transform_summary}


# ------------------------------------------------------------------------------------------------ metrics
def nmi(a: np.ndarray, b: np.ndarray, bins: int = 48) -> float:
    """Studholme normalised mutual information (H(a)+H(b))/H(a,b) in [1, 2] on paired samples."""
    if a.size < 100:
        return float("nan")
    lo_a, hi_a = np.percentile(a, [0.5, 99.5])
    lo_b, hi_b = np.percentile(b, [0.5, 99.5])
    if hi_a <= lo_a or hi_b <= lo_b:
        return 1.0
    h, _, _ = np.histogram2d(np.clip(a, lo_a, hi_a), np.clip(b, lo_b, hi_b), bins=bins, range=[[lo_a, hi_a], [lo_b, hi_b]])
    p = h / h.sum()
    pa, pb = p.sum(1), p.sum(0)
    ent = lambda q: -(q[q > 0] * np.log(q[q > 0])).sum()
    return float((ent(pa) + ent(pb)) / max(ent(p), 1e-12))


def ncc(a: np.ndarray, b: np.ndarray) -> float:
    if a.size < 10 or a.std() == 0 or b.std() == 0:
        return float("nan")
    return float(np.corrcoef(a, b)[0, 1])


def foreground_mask(vol: Volume) -> np.ndarray:
    """Automatic foreground: lowest of two multi-Otsu thresholds (background vs. everything brighter)."""
    img = sitk.Cast(vol.to_sitk(), sitk.sitkFloat32)
    lab = sitk.OtsuMultipleThresholds(img, 2, 0, 128, False)
    return sitk.GetArrayFromImage(lab) > 0


def _qc_grid(grid: GridSpec, max_voxels: int) -> GridSpec:
    n = grid.n_voxels
    if n <= max_voxels:
        return grid
    f = int(np.ceil((n / max_voxels) ** (1 / 3)))
    shape = tuple(max(2, int(np.ceil(s / f))) for s in grid.shape)
    sp = tuple(grid.spacing[i] * (grid.shape[2 - i] - 1) / max(shape[2 - i] - 1, 1) for i in range(3))
    return GridSpec(shape, sp, grid.origin, grid.dir_matrix)


def local_deformation(field: DisplacementField, mask: Optional[np.ndarray] = None, chunk_z: int = 24,
                      want_bending: bool = True) -> dict:
    """Jacobian determinant of x -> x + u(x) (map fixed -> moving), principal stretches inside ``mask`` and bending energy.

    F = I + grad(u) (physical gradient). Returns ``det`` (float32 volume) plus, for voxels in ``mask`` only, the largest/smallest
    singular value of F (``smax``, ``smin`` aligned with ``np.flatnonzero(mask)``), and ``bending`` (mean of the squared Frobenius
    norm of the Hessian of u, mm^-2)."""
    g, u = field.grid, field.array
    nz, ny, nx = g.shape
    sx, sy, sz = g.spacing
    Dinv = np.linalg.inv(g.dir_matrix)
    det = np.empty((nz, ny, nx), np.float32)
    smax, smin = [], []
    bend_sum, bend_n = 0.0, 0
    pad = 2 if want_bending else 1
    for z0 in range(0, nz, chunk_z):
        z1 = min(nz, z0 + chunk_z)
        a0, a1 = max(0, z0 - pad), min(nz, z1 + pad)
        blk = u[a0:a1].astype(np.float64)
        gz, gy, gx = (np.gradient(blk, h, axis=ax) for h, ax in ((sz, 0), (sy, 1), (sx, 2)))
        sl = slice(z0 - a0, z1 - a0)
        Js = np.stack([gx[sl], gy[sl], gz[sl]], axis=-1)  # (..., a, i)
        F = np.eye(3) + Js @ Dinv
        det[z0:z1] = np.linalg.det(F)
        if mask is not None:
            m = mask[z0:z1]
            if m.any():
                sv = np.linalg.svd(F[m], compute_uv=False)
                smax.append(sv[:, 0])
                smin.append(sv[:, 2])
        if want_bending:
            tot = np.zeros(blk.shape[:3])
            for first in (gx, gy, gz):
                for h, ax in ((sx, 2), (sy, 1), (sz, 0)):
                    H = np.gradient(first, h, axis=ax)
                    tot += (H**2).sum(-1)
            bend_sum += float(tot[sl].sum())
            bend_n += tot[sl].size
    out = {"det": det, "bending": bend_sum / max(bend_n, 1) if want_bending else None}
    if mask is not None:
        out["smax"] = np.concatenate(smax) if smax else np.empty(0)
        out["smin"] = np.concatenate(smin) if smin else np.empty(0)
    return out


def jacobian_stats(det: np.ndarray, valid: Optional[np.ndarray] = None) -> dict:
    d = det[valid] if valid is not None else det.ravel()
    if d.size == 0:
        return {"n": 0}
    return {"n": int(d.size), "min": float(d.min()), "max": float(d.max()), "p1": float(np.percentile(d, 1)),
            "p99": float(np.percentile(d, 99)), "mean": float(d.mean()), "fraction_nonpositive": float(np.mean(d <= 0))}


# ------------------------------------------------------------------------------------------------ the assessment
def _add(reasons, code, severity, message, value=None, threshold=None):
    reasons.append({"code": code, "severity": severity, "message": message,
                    "value": None if value is None else float(value), "threshold": threshold if threshold is None else
                    (list(threshold) if isinstance(threshold, tuple) else float(threshold))})


def _stop_converged(desc: str) -> bool:
    d = desc.lower()
    return not any(k in d for k in ("maximum number", "limit", "exceeded", "reached"))


def assess_registration(transform: Transform, fixed=None, moving=None, *, result=None, initial: Optional[Transform] = None,
                        fixed_mask=None, moving_mask=None, fixed_foreground=None, moving_foreground=None,
                        landmarks: Optional[tuple] = None, surfaces: Optional[tuple] = None, bone_mask=None,
                        rigid_anatomy: bool = False, allow_scaling: bool = False, thresholds: Optional[QCThresholds] = None,
                        qc_max_voxels: int = 2_500_000, seed: int = 0) -> RegistrationReport:
    """Assess ``transform`` (fixed -> moving). Every input except ``transform`` is optional; checks run for what is supplied.

    * ``fixed``/``moving`` (Volume-like): similarity before (``initial`` or identity) vs after (NMI, NCC on the overlap, plus a
      null NMI from spatially shifted copies), foreground Dice (automatic multi-Otsu unless ``*_foreground`` masks are given),
      overlap of the fixed grid with the moving volume.
    * ``result`` (``RegistrationResult``): final metric, convergence reason, iterations are copied into the report.
    * ``landmarks=(fixed_pts, moving_pts)``: TRE after registration (``fdt_validation.target_registration_error``).
    * ``surfaces=(fixed_v, fixed_f, moving_v, moving_f)``: surface distances after registration (``fdt_validation.surface_distances``).
    * ``bone_mask`` (fixed grid): local principal stretches of the transform inside bone must be 1 +- ``bone_stretch_tol``.
    * ``rigid_anatomy``: the transform is declared to move a single rigid structure (same bone, same patient): the linear
      part must have singular values within 1 +- ``sv_tol`` unless ``allow_scaling``; a reflection always BLOCKs.
    """
    th = thresholds or QCThresholds()
    reasons: list = []
    sec: dict = {}
    digest = transform.digest()
    fgrid = GridSpec.from_any(fixed) if fixed is not None else None

    # ---- optimisation info
    if result is not None:
        sec["optimisation"] = {"final_metric": result.final_metric, "metric": result.metric_name, "stop_condition": result.stop_condition,
                               "iterations": result.iterations, "n_starts": result.n_starts,
                               "converged_by_criterion": _stop_converged(result.stop_condition)}
        if not sec["optimisation"]["converged_by_criterion"]:
            _add(reasons, "OPTIMISER_ITERATION_LIMIT", "INFO", f"optimiser stopped by its iteration limit: {result.stop_condition}")

    # ---- linear part: plausibility (a) and global motion bounds (c)
    linear_ok = not transform.is_deformable
    if linear_ok:
        A = transform.linear_part()
        sv = np.linalg.svd(A, compute_uv=False)
        det = float(np.linalg.det(A))
        lin = {"singular_values": sv.tolist(), "det": det, "max_abs_scale_deviation": float(np.abs(sv - 1).max()),
               "rotation_deg": transform.rotation_deg(), "translation_mm": transform.translation().tolist()}
        sec["linear"] = lin
        if det <= 0:
            _add(reasons, "REFLECTION_OR_SINGULAR", "BLOCK", f"linear part has determinant {det:.3g} <= 0 (reflection or singular)", det, 0.0)
        if rigid_anatomy and not allow_scaling:
            dev = lin["max_abs_scale_deviation"]
            if dev > th.sv_tol:
                _add(reasons, "SCALING_ON_RIGID_ANATOMY", "BLOCK",
                     f"rigid anatomy declared but singular values {np.round(sv, 4).tolist()} deviate {dev:.3f} > {th.sv_tol} from 1", dev, th.sv_tol)
            elif dev > th.sv_review_fraction * th.sv_tol:
                _add(reasons, "SCALING_ON_RIGID_ANATOMY_MARGINAL", "REVIEW", f"singular values deviate {dev:.3f} from 1", dev, th.sv_review_fraction * th.sv_tol)
        else:
            lo, hi = float(sv.min()), float(sv.max())
            if lo < th.allowed_scale_block[0] or hi > th.allowed_scale_block[1]:
                _add(reasons, "IMPLAUSIBLE_SCALE", "BLOCK", f"singular values {np.round(sv, 3).tolist()} outside {th.allowed_scale_block}", max(1 - lo, hi - 1), th.allowed_scale_block)
            elif lo < th.allowed_scale_review[0] or hi > th.allowed_scale_review[1]:
                _add(reasons, "LARGE_SCALE", "REVIEW", f"singular values {np.round(sv, 3).tolist()} outside {th.allowed_scale_review}", max(1 - lo, hi - 1), th.allowed_scale_review)
        ang = lin["rotation_deg"]
        if ang > th.rotation_block_deg:
            _add(reasons, "IMPLAUSIBLE_ROTATION", "BLOCK", f"rotation {ang:.1f} deg > {th.rotation_block_deg}", ang, th.rotation_block_deg)
        elif ang > th.rotation_review_deg:
            _add(reasons, "LARGE_ROTATION", "REVIEW", f"rotation {ang:.1f} deg > {th.rotation_review_deg}", ang, th.rotation_review_deg)
    elif rigid_anatomy and bone_mask is None:
        _add(reasons, "RIGID_ANATOMY_UNVERIFIABLE", "REVIEW", "deformable transform on declared rigid anatomy and no bone_mask to verify near-rigidity")

    # ---- overlap with moving volume, global translation
    mgrid = GridSpec.from_any(moving) if moving is not None else None
    rng = np.random.default_rng(seed)
    if fgrid is not None and mgrid is not None:
        n = min(200_000, fgrid.n_voxels)
        ijk = np.stack([rng.integers(0, fgrid.shape[2], n), rng.integers(0, fgrid.shape[1], n), rng.integers(0, fgrid.shape[0], n)], 1)
        pm = transform.apply_to_points(fgrid.index_to_physical(ijk.astype(float)))
        mi = mgrid.physical_to_index(pm)
        inside = np.all((mi >= -0.5) & (mi <= np.asarray(mgrid.size_xyz) - 0.5), axis=1)
        ov = float(inside.mean())
        sec["overlap"] = {"fixed_fraction_inside_moving": ov}
        if ov < th.overlap_block:
            _add(reasons, "NO_OVERLAP", "BLOCK", f"only {ov:.1%} of the fixed grid maps inside the moving volume", ov, th.overlap_block)
        elif ov < th.overlap_review:
            _add(reasons, "LOW_OVERLAP", "REVIEW", f"only {ov:.1%} of the fixed grid maps inside the moving volume", ov, th.overlap_review)

    # ---- deformable: Jacobian, bone stretch, residual displacement
    qg = None
    if fgrid is not None and (not linear_ok or (bone_mask is not None)):
        qg = _qc_grid(fgrid, qc_max_voxels)
    if not linear_ok:
        if qg is None:
            raise RegistrationError("assess_registration needs `fixed` (its grid) to assess a deformable transform")
        fld = transform.to_displacement_field(qg)
        bm = None
        if bone_mask is not None:
            bv = as_volume(bone_mask, grid=fgrid)
            bmv = resample_volume(Volume(bv.array.astype(np.uint8), bv.spacing, bv.origin, bv.direction), qg, Transform.identity(), "nearest", 0)
            bm = ndimage.binary_erosion(bmv.array > 0, iterations=1)
            if not bm.any():
                bm = bmv.array > 0
        ld = local_deformation(fld, bm)
        js = jacobian_stats(ld["det"])
        js["bending_energy_mean_mm-2"] = ld["bending"]
        js["qc_grid_shape_zyx"] = list(qg.shape)
        sec["jacobian"] = js
        fr = js["fraction_nonpositive"]
        if fr > th.folding_block_fraction:
            _add(reasons, "FOLDING", "BLOCK", f"{fr:.3%} of voxels have Jacobian determinant <= 0 (folding)", fr, th.folding_block_fraction)
        elif fr > th.folding_review_fraction:
            _add(reasons, "FOLDING_MARGINAL", "REVIEW", f"{fr:.3%} of voxels have Jacobian determinant <= 0", fr, th.folding_review_fraction)
        if js["min"] < th.jac_min_review or js["max"] > th.jac_max_review:
            _add(reasons, "EXTREME_VOLUME_CHANGE", "REVIEW", f"Jacobian range [{js['min']:.2f}, {js['max']:.2f}] outside [{th.jac_min_review}, {th.jac_max_review}]",
                 max(th.jac_min_review - js["min"], js["max"] - th.jac_max_review), (th.jac_min_review, th.jac_max_review))
        # largest displacement after removing the best-fit global translation (median) - a crude "non-global" measure
        disp = fld.array.reshape(-1, 3).astype(np.float64)
        resid = np.linalg.norm(disp - np.median(disp, axis=0), axis=1)
        md = float(resid.max())
        sec["displacement"] = {"max_mm": float(np.linalg.norm(disp, axis=1).max()), "max_minus_median_translation_mm": md,
                               "p95_minus_median_translation_mm": float(np.percentile(resid, 95))}
        if md > th.max_displacement_block_mm:
            _add(reasons, "IMPLAUSIBLE_DISPLACEMENT", "BLOCK", f"non-global displacement up to {md:.1f} mm", md, th.max_displacement_block_mm)
        elif md > th.max_displacement_review_mm:
            _add(reasons, "LARGE_DISPLACEMENT", "REVIEW", f"non-global displacement up to {md:.1f} mm", md, th.max_displacement_review_mm)
        if bm is not None:
            lo, hi = 1 - th.bone_stretch_tol, 1 + th.bone_stretch_tol
            bad = (ld["smax"] > hi) | (ld["smin"] < lo)
            frac = float(bad.mean()) if bad.size else 0.0
            sec["bone_stretch"] = {"n_voxels": int(bad.size), "fraction_outside": frac, "tolerance": th.bone_stretch_tol,
                                   "stretch_min": float(ld["smin"].min()) if bad.size else None,
                                   "stretch_max": float(ld["smax"].max()) if bad.size else None,
                                   "stretch_p1": float(np.percentile(ld["smin"], 1)) if bad.size else None,
                                   "stretch_p99": float(np.percentile(ld["smax"], 99)) if bad.size else None}
            if frac > th.bone_fraction_block:
                _add(reasons, "BONE_DEFORMED", "BLOCK", f"{frac:.1%} of bone voxels have a principal stretch outside 1 +- {th.bone_stretch_tol}", frac, th.bone_fraction_block)
            elif frac > th.bone_fraction_review:
                _add(reasons, "BONE_DEFORMED_MARGINAL", "REVIEW", f"{frac:.1%} of bone voxels have a principal stretch outside 1 +- {th.bone_stretch_tol}", frac, th.bone_fraction_review)
    elif bone_mask is not None:
        # linear transform: the stretch is constant = singular values of the linear part
        sv = np.linalg.svd(transform.linear_part(), compute_uv=False)
        frac = float(np.abs(sv - 1).max() > th.bone_stretch_tol)
        sec["bone_stretch"] = {"fraction_outside": frac, "tolerance": th.bone_stretch_tol, "singular_values": sv.tolist(),
                               "note": "linear transform: stretch is uniform over the bone"}
        if frac > th.bone_fraction_block:
            _add(reasons, "BONE_DEFORMED", "BLOCK", f"linear part stretches bone: singular values {np.round(sv, 3).tolist()}", frac, th.bone_fraction_block)

    # ---- image similarity / Dice
    if fixed is not None and moving is not None:
        fv, mv = as_volume(fixed), as_volume(moving)
        before_T = initial if initial is not None else Transform.identity()
        sub = max(1, int(np.ceil((fv.array.size / 1_500_000) ** (1 / 3))))
        qgrid = _qc_grid(fv.grid, 1_500_000) if sub > 1 else fv.grid
        fi = resample_volume(fv, qgrid, Transform.identity(), "linear", 0, np.float32) if sub > 1 else fv
        fm_arr = None
        if fixed_mask is not None:
            fmv = as_volume(fixed_mask, grid=fv.grid)
            fm_arr = resample_volume(Volume(fmv.array.astype(np.uint8), fmv.spacing, fmv.origin, fmv.direction), qgrid, Transform.identity(), "nearest", 0).array > 0 if sub > 1 else fmv.array > 0
        ones = Volume(np.ones(mv.array.shape, np.uint8), mv.spacing, mv.origin, mv.direction)

        def moved(T, src, interp="linear", default=0.0):
            return resample_volume(src, qgrid, T, interp, default, np.float32 if interp == "linear" else None)

        def pair(T):
            m_img = moved(T, mv, "linear", float(mv.array.min()))
            valid = moved(T, ones, "nearest", 0).array > 0
            if fm_arr is not None:
                valid &= fm_arr
            return m_img.array, valid

        def sims(T):
            m_arr, valid = pair(T)
            a, b = fi.array[valid].astype(np.float64), m_arr[valid].astype(np.float64)
            if a.size > 400_000:
                sel = rng.choice(a.size, 400_000, replace=False)
                a, b = a[sel], b[sel]
            return {"nmi": nmi(a, b), "ncc": ncc(a, b), "n_voxels": int(valid.sum())}

        after = sims(transform)
        before = sims(before_T)
        # null similarity: moving shifted by +-25 % of the fixed extent along each axis (loses the anatomical correspondence)
        ext = fv.grid.extent_mm()
        nulls = []
        for ax in range(3):
            for sgn in (1, -1):
                off = np.zeros(3)
                off[ax] = sgn * 0.25 * ext[ax]
                shift = Transform.rigid(np.eye(3), off)
                nulls.append(sims(Transform.chain(shift, transform))["nmi"])
        null_nmi = float(np.nanmean(nulls)) if np.isfinite(nulls).any() else float("nan")
        gain = after["nmi"] - null_nmi
        sec["similarity"] = {"before": before, "after": after, "null_nmi_shifted": null_nmi, "nmi_gain_over_null": gain,
                             "nmi_improvement_vs_before": after["nmi"] - before["nmi"]}
        if np.isfinite(gain) and gain < th.min_similarity_gain:
            _add(reasons, "NO_SIMILARITY_GAIN", "REVIEW", f"NMI after registration exceeds that of spatially shifted copies by only {gain:.3f} (< {th.min_similarity_gain}): images may be unrelated or registration failed", gain, th.min_similarity_gain)
        if initial is not None and after["nmi"] < before["nmi"] - 1e-3:
            _add(reasons, "SIMILARITY_WORSE_THAN_INITIAL", "REVIEW", "NMI is lower than with the initial transform", after["nmi"] - before["nmi"], 0.0)
        # foreground Dice
        ffg = (as_volume(fixed_foreground, grid=fv.grid).array > 0) if fixed_foreground is not None else foreground_mask(fv)
        mfg_v = as_volume(moving_foreground, grid=mv.grid) if moving_foreground is not None else Volume(foreground_mask(mv).astype(np.uint8), mv.spacing, mv.origin, mv.direction)
        mfg_v = Volume(mfg_v.array.astype(np.uint8), mfg_v.spacing, mfg_v.origin, mfg_v.direction)
        ffg_v = Volume(ffg.astype(np.uint8), fv.spacing, fv.origin, fv.direction)
        ffg_q = resample_volume(ffg_v, qgrid, Transform.identity(), "nearest", 0).array > 0 if sub > 1 else ffg
        d_after = _dice(ffg_q, moved(transform, mfg_v, "nearest", 0).array > 0)
        d_before = _dice(ffg_q, moved(before_T, mfg_v, "nearest", 0).array > 0)
        sec["foreground_dice"] = {"before": d_before, "after": d_after, "method": "given masks" if fixed_foreground is not None else "multi-Otsu (lowest threshold)"}
        if d_after < th.dice_review:
            _add(reasons, "LOW_FOREGROUND_OVERLAP", "REVIEW", f"foreground Dice {d_after:.2f} < {th.dice_review}", d_after, th.dice_review)

    # ---- landmarks
    if landmarks is not None:
        fp, mp = np.asarray(landmarks[0], float).reshape(-1, 3), np.asarray(landmarks[1], float).reshape(-1, 3)
        pred = transform.apply_to_points(fp)
        tre = target_registration_error(mp, pred)
        sec["landmarks"] = {"n": tre.n, "tre_mean_mm": tre.mean, "tre_rms_mm": tre.rms, "tre_max_mm": tre.max,
                            "percentiles": percentile_report(tre.errors).to_dict()}
        if tre.mean > th.tre_block_mm:
            _add(reasons, "TRE_HIGH", "BLOCK", f"landmark TRE {tre.mean:.2f} mm > {th.tre_block_mm}", tre.mean, th.tre_block_mm)
        elif tre.mean > th.tre_review_mm:
            _add(reasons, "TRE_ELEVATED", "REVIEW", f"landmark TRE {tre.mean:.2f} mm > {th.tre_review_mm}", tre.mean, th.tre_review_mm)

    # ---- surfaces
    if surfaces is not None:
        fvv, ffc, mvv, mfc = surfaces
        mv_in_fixed = transform.apply_to_points(mvv, direction="moving_to_fixed")
        sd = surface_distances(fvv, ffc, mv_in_fixed, mfc)
        sec["surfaces"] = {"symmetric_rms_mm": sd.symmetric_rms, "symmetric_mean_mm": sd.symmetric_mean, "hd95_mm": sd.hd95,
                           "hausdorff_mm": sd.hausdorff, "sampling_resolution_mm": sd.sampling_resolution_mm}
        if sd.symmetric_rms > th.surface_block_mm:
            _add(reasons, "SURFACE_RESIDUAL_HIGH", "BLOCK", f"surface RMS {sd.symmetric_rms:.2f} mm > {th.surface_block_mm}", sd.symmetric_rms, th.surface_block_mm)
        elif sd.symmetric_rms > th.surface_review_mm:
            _add(reasons, "SURFACE_RESIDUAL_ELEVATED", "REVIEW", f"surface RMS {sd.symmetric_rms:.2f} mm > {th.surface_review_mm}", sd.symmetric_rms, th.surface_review_mm)

    verdict = "ACCEPT"
    for r in reasons:
        if SEV_RANK[r["severity"]] > VERDICT_RANK[verdict]:
            verdict = r["severity"]
    return RegistrationReport(verdict, reasons, sec, th.to_dict(), digest, transform.summary())


# ------------------------------------------------------------------------------------------------ gated application
def _gate(transform: Transform, report: RegistrationReport, override_reason: Optional[str]) -> dict:
    if report.transform_digest != transform.digest():
        raise RegistrationError("the QC report was computed for a different transform")
    qc = {"verdict": report.verdict, "reason_codes": report.reason_codes, "override_reason": None}
    if report.verdict == "BLOCK":
        if override_reason is None or len(str(override_reason).strip()) < 10:
            raise RegistrationBlockedError(
                f"registration BLOCKED ({', '.join(report.reason_codes)}); pass a meaningful override_reason (>= 10 chars) "
                "to apply it anyway - the reason is recorded in the provenance", report)
        qc["override_reason"] = str(override_reason).strip()
    elif override_reason:
        qc["override_reason"] = str(override_reason).strip()
    return qc


def apply_checked(transform: Transform, report: RegistrationReport, override_reason: Optional[str] = None) -> Transform:
    """Return a copy of ``transform`` whose provenance carries the QC verdict (and override reason). Raises
    ``RegistrationBlockedError`` on BLOCK without ``override_reason``. Use the returned transform for resampling."""
    qc = _gate(transform, report, override_reason)
    out = copy.copy(transform)
    out.provenance = dict(transform.provenance)
    out.provenance["qc"] = qc
    return out


@dataclass
class CheckedOutput:
    value: object
    provenance: dict


def resample_checked(moving, grid, transform: Transform, report: RegistrationReport, override_reason: Optional[str] = None,
                     **kw) -> CheckedOutput:
    """Gated ``resample_volume``."""
    t = apply_checked(transform, report, override_reason)
    return CheckedOutput(resample_volume(moving, grid, t, **kw), t.provenance)


@dataclass
class FusionResult:
    fused: Volume
    moved: Volume
    mode: str
    provenance: dict


def fuse(fixed, moving, transform: Transform, report: RegistrationReport, *, mode: str = "checkerboard",
         override_reason: Optional[str] = None, tiles: int = 8, alpha: float = 0.5, interpolation: str = "linear") -> FusionResult:
    """Resample ``moving`` into the fixed grid and combine: ``checkerboard`` | ``blend`` | ``difference`` | ``moved``.
    REFUSES (``RegistrationBlockedError``) when the report is BLOCK unless ``override_reason`` is given (recorded)."""
    from .viz import absolute_difference, checkerboard

    t = apply_checked(transform, report, override_reason)
    fv = as_volume(fixed)
    mv = resample_volume(moving, fv.grid, t, interpolation, float(as_volume(moving).array.min()))
    if mode == "checkerboard":
        fused = checkerboard(fv, mv, tiles)
    elif mode == "difference":
        fused = absolute_difference(fv, mv)
    elif mode == "blend":
        a, b = fv.array.astype(np.float32), mv.array.astype(np.float32)
        z = lambda x: (x - x.mean()) / max(x.std(), 1e-9)
        fused = Volume.like(fv.grid, alpha * z(a) + (1 - alpha) * z(b), name="blend")
    elif mode == "moved":
        fused = mv
    else:
        raise ValueError("mode must be checkerboard | blend | difference | moved")
    return FusionResult(fused, mv, mode, t.provenance)
