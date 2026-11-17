"""Intensity-based registration (SimpleITK ImageRegistrationMethod): rigid / similarity / affine and B-spline.

Everything returns a ``Transform`` FIXED -> MOVING in LPS mm. Randomness (metric sample points) is seeded, so repeated
runs with the same thread count give the same result.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np
import SimpleITK as sitk
from scipy.spatial.transform import Rotation

from .errors import RegistrationError
from .geometry import GridSpec, Volume, as_volume
from .landmarks import fit_landmarks
from .transform import Transform, make_provenance, nearest_rotation

METRICS = ("mattes_mi", "correlation", "mean_squares")
OPTIMIZERS = ("gd", "lbfgsb", "gdls")
INITS = ("geometry", "moments", "identity", "transform", "landmarks")


def set_max_threads(n: int = 2) -> None:
    """Cap ITK's global thread count (the machine is shared)."""
    sitk.ProcessObject.SetGlobalDefaultNumberOfThreads(int(n))


@dataclass
class RegistrationResult:
    transform: Transform
    final_metric: float  # optimiser metric at the finest level (ITK minimises: MI/correlation are negative)
    stop_condition: str
    iterations: int  # summed over levels
    metric_name: str
    optimizer: str
    init: str
    levels: list = field(default_factory=list)  # per level dict: shrink, sigma_mm, iterations, metric
    n_starts: int = 1
    start_metrics: list = field(default_factory=list)
    best_start: int = 0
    seconds: float = 0.0
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"transform": self.transform.summary(), "final_metric": self.final_metric, "stop_condition": self.stop_condition,
                "iterations": self.iterations, "metric": self.metric_name, "optimizer": self.optimizer, "init": self.init,
                "levels": self.levels, "n_starts": self.n_starts, "start_metrics": self.start_metrics,
                "best_start": self.best_start, "seconds": self.seconds, **self.extra}


# ---------------------------------------------------------------------------------------------------- helpers
def _img(v) -> sitk.Image:
    return sitk.Cast(as_volume(v).to_sitk(), sitk.sitkFloat32)


def _mask(m, grid: Optional[GridSpec] = None) -> Optional[sitk.Image]:
    if m is None:
        return None
    v = as_volume(m, grid=grid)
    return v.to_sitk(np.uint8) if v.array.dtype == np.uint8 else sitk.Cast(v.to_sitk() != 0, sitk.sitkUInt8)


def _matrix_of(tx: sitk.Transform) -> np.ndarray:
    t0 = np.array(tx.TransformPoint((0.0, 0.0, 0.0)))
    A = np.stack([np.array(tx.TransformPoint(e)) - t0 for e in ((1.0, 0, 0), (0, 1.0, 0), (0, 0, 1.0))], axis=1)
    M = np.eye(4)
    M[:3, :3], M[:3, 3] = A, t0
    return M


def _param_transform(mode: str, M: np.ndarray, centre: np.ndarray) -> sitk.Transform:
    A, t0 = M[:3, :3], M[:3, 3]
    if mode == "affine":
        tx = sitk.AffineTransform(3)
        tx.SetCenter(tuple(centre))
        tx.SetMatrix(tuple(A.ravel()))
        tx.SetTranslation(tuple(t0 + A @ centre - centre))
        return tx
    s = float(np.cbrt(max(np.linalg.det(A), 1e-12))) if mode == "similarity" else 1.0
    R = nearest_rotation(A / s)
    if mode == "rigid":
        tx = sitk.VersorRigid3DTransform()
        tx.SetCenter(tuple(centre))
        tx.SetMatrix(tuple(R.ravel()))
        tx.SetTranslation(tuple(t0 + R @ centre - centre))
        return tx
    rv = Rotation.from_matrix(R).as_rotvec()
    ang = float(np.linalg.norm(rv))
    axis = tuple(rv / ang) if ang > 1e-12 else (0.0, 0.0, 1.0)
    tr = t0 + s * R @ centre - centre
    return sitk.Similarity3DTransform(s, axis, ang, tuple(tr), tuple(centre))


def _centre_of(img: sitk.Image) -> np.ndarray:
    return np.array(img.TransformContinuousIndexToPhysicalPoint([(n - 1) / 2.0 for n in img.GetSize()]))


def _initial_matrix(fixed: sitk.Image, moving: sitk.Image, init: str, initial_transform, landmarks, landmark_mode) -> np.ndarray:
    if init == "identity":
        return np.eye(4)
    if init in ("geometry", "moments"):
        flag = sitk.CenteredTransformInitializerFilter.GEOMETRY if init == "geometry" else sitk.CenteredTransformInitializerFilter.MOMENTS
        tx = sitk.CenteredTransformInitializer(fixed, moving, sitk.Euler3DTransform(), flag)
        return _matrix_of(tx)
    if init == "transform":
        if initial_transform is None:
            raise RegistrationError("init='transform' needs initial_transform")
        return initial_transform.to_matrix()
    if init == "landmarks":
        if landmarks is None:
            raise RegistrationError("init='landmarks' needs landmarks=(fixed_pts, moving_pts)")
        return fit_landmarks(landmarks[0], landmarks[1], landmark_mode).to_matrix()
    raise ValueError(f"init must be one of {INITS}")


def _levels(fixed: sitk.Image, shrink, sigmas, min_voxels: int = 12):
    """Drop pyramid levels that would shrink the smallest axis below ``min_voxels``; sigmas (voxel units of the mean spacing) -> mm."""
    size = np.asarray(fixed.GetSize())
    msp = float(np.mean(fixed.GetSpacing()))
    keep = [(int(s), float(g)) for s, g in zip(shrink, sigmas) if size.min() / s >= min_voxels or s == 1]
    if not keep:
        keep = [(1, 0.0)]
    return [k[0] for k in keep], [k[1] * msp for k in keep]


def _configure(R: sitk.ImageRegistrationMethod, metric, bins, sampling, fraction, seed, fmask, mmask):
    if metric == "mattes_mi":
        R.SetMetricAsMattesMutualInformation(numberOfHistogramBins=int(bins))
    elif metric == "correlation":
        R.SetMetricAsCorrelation()
    elif metric == "mean_squares":
        R.SetMetricAsMeanSquares()
    else:
        raise ValueError(f"metric must be one of {METRICS}")
    if sampling == "random":
        R.SetMetricSamplingStrategy(R.RANDOM)
        R.SetMetricSamplingPercentage(float(fraction), int(seed))
    elif sampling == "regular":
        R.SetMetricSamplingStrategy(R.REGULAR)
        R.SetMetricSamplingPercentage(float(fraction), int(seed))
    else:
        R.SetMetricSamplingStrategy(R.NONE)
    if fmask is not None:
        R.SetMetricFixedMask(fmask)
    if mmask is not None:
        R.SetMetricMovingMask(mmask)
    R.SetInterpolator(sitk.sitkLinear)


def _set_optimizer(R, optimizer, iterations, learning_rate, min_step):
    if optimizer == "gd":
        R.SetOptimizerAsRegularStepGradientDescent(learningRate=learning_rate, minStep=min_step, numberOfIterations=int(iterations),
                                                   relaxationFactor=0.5, gradientMagnitudeTolerance=1e-8)
    elif optimizer == "gdls":
        R.SetOptimizerAsGradientDescentLineSearch(learningRate=learning_rate, numberOfIterations=int(iterations),
                                                  convergenceMinimumValue=1e-6, convergenceWindowSize=8)
    elif optimizer == "lbfgsb":
        R.SetOptimizerAsLBFGSB(gradientConvergenceTolerance=1e-6, numberOfIterations=int(iterations),
                               maximumNumberOfCorrections=5, maximumNumberOfFunctionEvaluations=int(iterations) * 4,
                               costFunctionConvergenceFactor=1e7)
    else:
        raise ValueError(f"optimizer must be one of {OPTIMIZERS}")
    R.SetOptimizerScalesFromPhysicalShift()


def _execute(fixed, moving, tx, *, metric, bins, sampling, fraction, seed, fmask, mmask, optimizer, iterations, lr, min_step,
             shrink, sigmas_mm, moving_initial=None, bspline_scale=None):
    R = sitk.ImageRegistrationMethod()
    _configure(R, metric, bins, sampling, fraction, seed, fmask, mmask)
    _set_optimizer(R, optimizer, iterations, lr, min_step)
    R.SetShrinkFactorsPerLevel(shrink)
    R.SetSmoothingSigmasPerLevel(sigmas_mm)
    R.SmoothingSigmasAreSpecifiedInPhysicalUnitsOn()
    if bspline_scale is not None:
        R.SetInitialTransformAsBSpline(tx, inPlace=True, scaleFactors=bspline_scale)
    else:
        R.SetInitialTransform(tx, inPlace=False)
    if moving_initial is not None:
        R.SetMovingInitialTransform(moving_initial)
    log = {"level": 0, "iters": 0, "per_level": []}

    def on_level():
        log["per_level"].append({"iterations": 0, "metric": float("nan")})
        log["level"] += 1

    def on_iter():
        if log["per_level"]:
            log["per_level"][-1]["iterations"] += 1
            log["per_level"][-1]["metric"] = float(R.GetMetricValue())
        log["iters"] += 1

    R.AddCommand(sitk.sitkMultiResolutionIterationEvent, on_level)
    R.AddCommand(sitk.sitkIterationEvent, on_iter)
    out = R.Execute(fixed, moving)
    per = log["per_level"]
    for i, (s, g) in enumerate(zip(shrink, sigmas_mm)):
        if i < len(per):
            per[i].update({"level": i, "shrink": int(s), "sigma_mm": float(g)})
    return out, float(R.GetMetricValue()), str(R.GetOptimizerStopConditionDescription()), int(log["iters"]), per


def register_intensity(fixed, moving, *, mode: str = "rigid", metric: str = "mattes_mi", init: str = "geometry",
                       initial_transform: Optional[Transform] = None, landmarks=None, landmark_mode: str = "rigid",
                       fixed_mask=None, moving_mask=None, shrink_factors: Sequence[int] = (4, 2, 1),
                       smoothing_sigmas: Sequence[float] = (2.0, 1.0, 0.0), optimizer: str = "gd",
                       iterations: int = 150, learning_rate: float = 1.0, min_step: float = 1e-4, histogram_bins: int = 50,
                       sampling: str = "random", sampling_fraction: float = 0.25, seed: int = 12345,
                       multi_start: bool = False, start_angles_deg: Sequence[float] = (20.0,), max_starts: int = 7,
                       inputs_sha256: Optional[Sequence[str]] = None) -> RegistrationResult:
    """Linear intensity registration of ``moving`` onto ``fixed``.

    mode: ``rigid`` (6 dof, VersorRigid3D) | ``similarity`` (7) | ``affine`` (12).
    metric: ``mattes_mi`` (multimodal) | ``correlation`` / ``mean_squares`` (monomodal; mean_squares needs the same intensity scale).
    init: ``geometry`` (grid centres) | ``moments`` (intensity centres of mass) | ``identity`` | ``transform`` (supplied
    ``initial_transform``) | ``landmarks`` (``landmarks=(fixed_pts, moving_pts)`` fitted with ``landmark_mode``).
    Pyramid: ``shrink_factors`` with Gaussian ``smoothing_sigmas`` given in voxels of the fixed grid (converted to mm, i.e.
    physical units), levels too small for the volume are dropped. The rotation centre is the fixed grid centre; parameter scales
    come from the physical shift of the grid, so rotations and translations are commensurate in mm.
    ``multi_start``: besides the initial pose, try +- ``start_angles_deg`` rotations about each axis (at most ``max_starts`` starts
    in total) at the coarsest pyramid level with a short optimisation; the best start is refined with the full schedule.
    Random metric sampling uses ``seed``. Optional masks restrict the metric.
    """
    if mode not in ("rigid", "similarity", "affine"):
        raise ValueError("mode must be rigid | similarity | affine")
    t0 = time.time()
    fx, mv = _img(fixed), _img(moving)
    fm, mm = _mask(fixed_mask, GridSpec.from_any(fixed)), _mask(moving_mask, GridSpec.from_any(moving))
    M0 = _initial_matrix(fx, mv, init, initial_transform, landmarks, landmark_mode)
    centre = _centre_of(fx)
    shrink, sig = _levels(fx, shrink_factors, smoothing_sigmas)
    kw = dict(metric=metric, bins=histogram_bins, sampling=sampling, fraction=sampling_fraction, seed=seed, fmask=fm, mmask=mm,
              optimizer=optimizer, lr=learning_rate, min_step=min_step)
    start_metrics, best = [], 0
    if multi_start:
        starts = [M0]
        for ang in start_angles_deg:
            for ax in range(3):
                for sgn in (1, -1):
                    rv = np.zeros(3)
                    rv[ax] = sgn * np.radians(ang)
                    Rc = np.eye(4)
                    Rc[:3, :3] = Rotation.from_rotvec(rv).as_matrix()
                    Rc[:3, 3] = centre - Rc[:3, :3] @ centre
                    starts.append(M0 @ Rc)  # rotate the fixed-frame points about the fixed centre first
        starts = starts[: max(1, int(max_starts))]
        coarse = ([shrink[0]], [sig[0]])
        scored = []
        for M in starts:
            tx = _param_transform(mode, M, centre)
            out, val, *_ = _execute(fx, mv, tx, iterations=max(30, iterations // 3), shrink=coarse[0], sigmas_mm=coarse[1], **kw)
            scored.append((val, _matrix_of(out)))
        best = int(np.argmin([s[0] for s in scored]))
        start_metrics = [float(s[0]) for s in scored]
        M0 = scored[best][1]
    tx = _param_transform(mode, M0, centre)
    out, val, stop, iters, per = _execute(fx, mv, tx, iterations=iterations, shrink=shrink, sigmas_mm=sig, **kw)
    params = {"mode": mode, "metric": metric, "init": init, "optimizer": optimizer, "iterations": iterations, "shrink_factors": shrink,
              "smoothing_sigmas_mm": sig, "sampling": sampling, "sampling_fraction": sampling_fraction, "seed": seed,
              "histogram_bins": histogram_bins, "multi_start": multi_start, "masks": [fm is not None, mm is not None],
              "threads": int(sitk.ProcessObject.GetGlobalDefaultNumberOfThreads())}
    T = Transform.from_matrix(_matrix_of(out), kind=mode, provenance=make_provenance(f"intensity_{mode}_{metric}", params, inputs_sha256))
    return RegistrationResult(T, val, stop, iters, metric, optimizer, init, per, len(start_metrics) or 1, start_metrics, best,
                              time.time() - t0)


def register_bspline(fixed, moving, *, initial: Optional[Transform] = None, metric: str = "mattes_mi",
                     mesh_sizes: Sequence[int] = (2, 4, 8), fixed_mask=None, moving_mask=None,
                     shrink_factors: Sequence[int] = (4, 2, 1), smoothing_sigmas: Sequence[float] = (2.0, 1.0, 0.0),
                     optimizer: str = "gd", iterations: int = 60, learning_rate: float = 1.0, min_step: float = 1e-4,
                     histogram_bins: int = 50, sampling: str = "random", sampling_fraction: float = 0.3, seed: int = 12345,
                     smooth_sigma_mm: float = 0.0, inputs_sha256: Optional[Sequence[str]] = None) -> RegistrationResult:
    """Deformable B-spline registration initialised from a linear ``initial`` transform (the affine result).

    Model: ``x_moving = A(B(x_fixed))`` with ``A`` = ``initial`` and ``B`` a cubic B-spline displacement defined on the fixed grid.
    ``mesh_sizes``: control-point CELLS per axis at each pyramid level (coarse -> fine; each must be an integer multiple of the
    first) = the multi-level control-point spacing. The coarse initial grid plus the progressive refinement is the main
    regulariser; SimpleITK offers no explicit bending-energy penalty, so ``smooth_sigma_mm > 0`` additionally smooths the final
    displacement field (a diffusion-style regulariser applied post hoc) and ``assess_registration`` reports the bending energy and
    the Jacobian statistics. The result's ``transform`` is a composite ``[B, A]`` (use ``to_displacement_field`` for a dense field).
    """
    t0 = time.time()
    if optimizer == "lbfgsb" and len(mesh_sizes) > 1:
        raise ValueError("LBFGSB needs fixed-size parameters: use a single mesh size, or optimizer='gd'/'gdls' for multi-level refinement")
    fx, mv = _img(fixed), _img(moving)
    fm, mm = _mask(fixed_mask, GridSpec.from_any(fixed)), _mask(moving_mask, GridSpec.from_any(moving))
    A = np.eye(4) if initial is None else initial.to_matrix()
    shrink, sig = _levels(fx, shrink_factors, smoothing_sigmas)
    mesh = list(mesh_sizes)[-len(shrink):] if len(mesh_sizes) >= len(shrink) else list(mesh_sizes)
    if len(mesh) < len(shrink):
        shrink, sig = shrink[-len(mesh):], sig[-len(mesh):]
    base = int(mesh[0])
    scale = []
    for m in mesh:
        if m % base:
            raise ValueError("mesh_sizes must be integer multiples of the first entry")
        scale.append(m // base)
    tx = sitk.BSplineTransformInitializer(fx, [base] * 3, order=3)
    moving_init = sitk.AffineTransform(3)
    moving_init.SetMatrix(tuple(A[:3, :3].ravel()))
    moving_init.SetTranslation(tuple(A[:3, 3]))
    out, val, stop, iters, per = _execute(fx, mv, tx, metric=metric, bins=histogram_bins, sampling=sampling, fraction=sampling_fraction,
                                          seed=seed, fmask=fm, mmask=mm, optimizer=optimizer, iterations=iterations, lr=learning_rate,
                                          min_step=min_step, shrink=shrink, sigmas_mm=sig, moving_initial=moving_init,
                                          bspline_scale=scale)
    params = {"metric": metric, "mesh_sizes": mesh, "optimizer": optimizer, "iterations": iterations, "shrink_factors": shrink,
              "smoothing_sigmas_mm": sig, "sampling_fraction": sampling_fraction, "seed": seed, "smooth_sigma_mm": smooth_sigma_mm,
              "regularisation": "coarse-to-fine control grid" + (" + post-hoc Gaussian smoothing of the field" if smooth_sigma_mm > 0 else "")
                                + "; no explicit bending-energy penalty (not available in SimpleITK)"}
    prov = make_provenance("intensity_bspline", params, inputs_sha256)
    B = Transform.from_bspline_sitk(sitk.BSplineTransform(out), provenance=prov)
    if smooth_sigma_mm > 0:
        g = GridSpec.from_any(fixed)
        fld = B.to_displacement_field(g)
        arr = fld.array.astype(np.float64)
        sm = np.stack([sitk.GetArrayFromImage(sitk.SmoothingRecursiveGaussian(_cimg(arr[..., c], g), smooth_sigma_mm))
                       for c in range(3)], axis=-1)
        B = Transform.from_field(sm.astype(np.float32), g, provenance=prov)
    full = Transform.chain(B, Transform.from_matrix(A, provenance=initial.provenance if initial is not None else None),
                           provenance=make_provenance("intensity_bspline", params, inputs_sha256, initial=None if initial is None else initial.provenance))
    return RegistrationResult(full, val, stop, iters, metric, optimizer, "affine" if initial is not None else "identity", per, 1, [], 0,
                              time.time() - t0, {"mesh_sizes": mesh})


def _cimg(a: np.ndarray, g: GridSpec) -> sitk.Image:
    img = sitk.GetImageFromArray(np.ascontiguousarray(a))
    img.SetSpacing(g.spacing)
    img.SetOrigin(g.origin)
    img.SetDirection(tuple(g.dir_matrix.ravel()))
    return img
