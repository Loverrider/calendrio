"""Rigid CT/MR registration; SimpleITK returns fixed->moving, our API returns its inverse."""
from __future__ import annotations

import time
from typing import Callable, Optional

import numpy as np
import SimpleITK as sitk

from .rigid import RegistrationResult, apply_transform, validate_rigid


def transform_image_geometry(image: sitk.Image, matrix) -> sitk.Image:
    """Rigidly move a native grid without resampling its voxel values or labels."""
    m = validate_rigid(matrix)
    out = sitk.Image(image)
    direction = np.asarray(image.GetDirection()).reshape(3, 3)
    out.SetDirection(tuple((m[:3, :3] @ direction).ravel()))
    out.SetOrigin(tuple(apply_transform([image.GetOrigin()], m)[0]))
    return out


def _matrix(transform) -> np.ndarray:
    o = np.asarray(transform.TransformPoint((0.0, 0.0, 0.0)))
    m = np.eye(4)
    m[:3, 3] = o
    for i in range(3):
        p = np.eye(3)[i]
        m[:3, i] = np.asarray(transform.TransformPoint(tuple(p))) - o
    return validate_rigid(m)


def _prepare(image):
    if image.GetDimension() != 3 or image.GetNumberOfComponentsPerPixel() != 1 or min(image.GetSize()) < 8:
        raise ValueError("intensity registration requires scalar 3D volumes with at least 8 voxels per axis")
    a = sitk.GetArrayViewFromImage(image)
    if not np.isfinite(a).all() or float(np.max(a)) <= float(np.min(a)):
        raise ValueError("registration requires finite, non-constant image intensities")
    geometry = np.r_[image.GetSpacing(), image.GetOrigin(), image.GetDirection()]
    d = np.asarray(image.GetDirection()).reshape(3, 3)
    if not np.isfinite(geometry).all() or min(image.GetSpacing()) <= 0 or not np.allclose(d.T @ d, np.eye(3), atol=1e-5):
        raise ValueError("invalid physical image geometry")
    factors = [max(1, int(np.ceil(n / 128))) for n in image.GetSize()]
    return sitk.Cast(sitk.Shrink(image, factors), sitk.sitkFloat32), factors


def _overlap(fixed, moving, fixed_to_moving):
    axes = [np.linspace(0, n - 1, 8) for n in fixed.GetSize()]
    indices = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    d = np.asarray(fixed.GetDirection()).reshape(3, 3)
    physical = (indices * fixed.GetSpacing()) @ d.T + fixed.GetOrigin()
    mapped = apply_transform(physical, fixed_to_moving)
    md = np.asarray(moving.GetDirection()).reshape(3, 3)
    mi = ((mapped - moving.GetOrigin()) @ md) / moving.GetSpacing()
    return float(np.mean(np.all((mi >= -0.5) & (mi <= np.array(moving.GetSize()) - 0.5), axis=1)))


def register_images(fixed: sitk.Image, moving: sitk.Image, *, initial=None,
                    max_iterations: int = 200, min_overlap: float = 0.25,
                    timeout_s: float = 120.0, check_cancel: Optional[Callable] = None) -> RegistrationResult:
    f, fs = _prepare(fixed)
    m, ms = _prepare(moving)
    if not 1 <= max_iterations <= 1000 or not 0 < min_overlap <= 1 or timeout_s <= 0:
        raise ValueError("invalid registration iteration, overlap or time limit")
    init = sitk.CenteredTransformInitializer(f, m, sitk.Euler3DTransform(),
                                            sitk.CenteredTransformInitializerFilter.GEOMETRY)
    if initial is not None:
        inv = np.linalg.inv(validate_rigid(initial))
        center = np.asarray(init.GetCenter())
        init.SetMatrix(tuple(inv[:3, :3].ravel()))
        init.SetTranslation(tuple(inv[:3, 3] - center + inv[:3, :3] @ center))
    registration = sitk.ImageRegistrationMethod()
    registration.SetNumberOfThreads(1)
    registration.SetMetricAsMattesMutualInformation(numberOfHistogramBins=32)
    registration.SetMetricSamplingStrategy(registration.REGULAR)
    registration.SetMetricSamplingPercentage(0.25, seed=42)
    registration.SetInterpolator(sitk.sitkLinear)
    registration.SetOptimizerAsRegularStepGradientDescent(learningRate=1.0, minStep=0.001,
                                                         numberOfIterations=max_iterations,
                                                         gradientMagnitudeTolerance=1e-7)
    registration.SetOptimizerScalesFromPhysicalShift()
    registration.SetShrinkFactorsPerLevel([4, 2, 1])
    registration.SetSmoothingSigmasPerLevel([2.0, 1.0, 0.0])
    registration.SmoothingSigmasAreSpecifiedInPhysicalUnitsOn()
    registration.SetInitialTransform(init, inPlace=False)
    start = time.monotonic()
    interruption = []

    def iteration():
        try:
            if check_cancel:
                check_cancel()
            if time.monotonic() - start > timeout_s:
                raise TimeoutError("image registration exceeded its time limit")
        except Exception as error:
            interruption.append(error)
            registration.StopRegistration()

    registration.AddCommand(sitk.sitkIterationEvent, iteration)
    if check_cancel:
        check_cancel()
    try:
        output = registration.Execute(f, m)
    except RuntimeError as error:
        if interruption:
            raise interruption[0]
        raise ValueError(f"intensity registration failed: {error}") from error
    if interruption:
        raise interruption[0]
    stop = registration.GetOptimizerStopConditionDescription()
    if "maximum number" in stop.lower():
        raise ValueError("intensity registration did not converge within the iteration limit")
    fixed_to_moving = _matrix(output)
    forward = validate_rigid(np.linalg.inv(fixed_to_moving))
    overlap = _overlap(fixed, moving, fixed_to_moving)
    metric = float(registration.GetMetricValue())
    if not np.isfinite(metric) or overlap < min_overlap:
        raise ValueError("intensity registration has insufficient overlap or a non-finite objective")
    return RegistrationResult(forward, "mutual_information", int(registration.GetOptimizerIteration()) + 1,
                              {"negative_mutual_information": metric, "overlap_fraction": overlap,
                               "optimizer_stop": stop, "fixed_shrink": fs, "moving_shrink": ms,
                               "validation_tre": None},
                              ["Mutual information is not an error in millimetres",
                               "Rigid registration cannot correct tissue deformation or acquisition artefacts",
                               "Optimization uses downsampled images; original voxel data are not resampled"])
