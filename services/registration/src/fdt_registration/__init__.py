"""fdt_registration: multimodal registration engine with anatomical-plausibility QC (see docs/modules/registration.md)."""
from .apply import resample_volume, transform_landmarks, transform_mesh_vertices, transform_points
from .errors import NonLinearTransformError, RegistrationBlockedError, RegistrationError
from .geometry import GridSpec, Volume, as_volume
from .intensity import RegistrationResult, register_bspline, register_intensity, set_max_threads
from .landmarks import (LandmarkCheck, check_landmark_set, fiducial_registration_error, fit_landmarks,
                        leave_one_out_tre)
from .qc import (QCThresholds, RegistrationReport, apply_checked, assess_registration, fuse, jacobian_stats,
                 local_deformation, resample_checked)
from .surface import SurfaceRegistrationResult, register_surfaces, surface_distance_per_vertex
from .transform import DisplacementField, Transform, make_provenance
from .viz import absolute_difference, checkerboard, jacobian_volume

__version__ = "0.1.0"
