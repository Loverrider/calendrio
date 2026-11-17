"""fdt_registration: registration for the facial digital twin (see docs/modules/registration.md, docs/REGISTRATION.md).

Two layers, one package:

* WORKFLOW layer (used by the API; matrices are MOVING -> FIXED, ``p_fixed = R p_moving + t``):
  ``RegistrationResult, apply_transform, fit_landmarks, register_surfaces, validate_rigid, register_images,
  transform_image_geometry``. Their signatures and behaviour are frozen.
* ENGINE layer (``Transform`` is FIXED -> MOVING, ITK resampling convention; ``Transform.from_moving_to_fixed_matrix`` /
  ``Transform.to_moving_to_fixed_matrix`` convert): affine / deformable / landmark / surface registration, QC verdicts.
  Names that would clash with the workflow layer carry a suffix: ``IntensityRegistrationResult``,
  ``fit_landmark_transform``, ``register_surfaces_icp``.

No clinical accuracy claim is attached to either layer.
"""
from .rigid import RegistrationResult, apply_transform, fit_landmarks, register_surfaces, validate_rigid
from .images import register_images, transform_image_geometry
from .apply import resample_volume, transform_landmarks, transform_mesh_vertices, transform_points
from .errors import NonLinearTransformError, RegistrationBlockedError, RegistrationError
from .geometry import GridSpec, Volume, as_volume
from .intensity import RegistrationResult as IntensityRegistrationResult
from .intensity import register_bspline, register_intensity, set_max_threads
from .landmarks import LandmarkCheck, check_landmark_set, fiducial_registration_error, leave_one_out_tre
from .landmarks import fit_landmarks as fit_landmark_transform
from .qc import (QCThresholds, RegistrationReport, apply_checked, assess_registration, fuse, jacobian_stats,
                 local_deformation, resample_checked)
from .surface import SurfaceRegistrationResult, surface_distance_per_vertex
from .surface import register_surfaces as register_surfaces_icp
from .transform import DisplacementField, Transform, make_provenance
from .viz import absolute_difference, checkerboard, jacobian_volume

__version__ = "0.1.0"
__all__ = [
    # workflow layer (frozen)
    "RegistrationResult", "apply_transform", "fit_landmarks", "register_surfaces", "validate_rigid", "register_images",
    "transform_image_geometry",
    # engine layer
    "Transform", "DisplacementField", "GridSpec", "Volume", "as_volume", "make_provenance",
    "IntensityRegistrationResult", "register_intensity", "register_bspline", "set_max_threads",
    "fit_landmark_transform", "fiducial_registration_error", "leave_one_out_tre", "check_landmark_set", "LandmarkCheck",
    "register_surfaces_icp", "SurfaceRegistrationResult", "surface_distance_per_vertex",
    "resample_volume", "transform_points", "transform_mesh_vertices", "transform_landmarks",
    "assess_registration", "RegistrationReport", "QCThresholds", "apply_checked", "resample_checked", "fuse",
    "jacobian_stats", "local_deformation", "checkerboard", "absolute_difference", "jacobian_volume",
    "RegistrationError", "RegistrationBlockedError", "NonLinearTransformError",
]
