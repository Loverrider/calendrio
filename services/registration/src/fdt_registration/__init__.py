"""fdt_registration.

Two layers currently live in this package and are being unified:

* the rigid workflow used by the API (`rigid.py`, `images.py`) - exported at the top level;
* the wider engine (affine, deformable, QC verdicts) in the other submodules, imported
  explicitly from them (e.g. `from fdt_registration.qc import assess_registration`).

No clinical accuracy claim is attached to either.
"""
from .rigid import RegistrationResult, apply_transform, fit_landmarks, register_surfaces, validate_rigid
from .images import register_images, transform_image_geometry

__version__ = "0.1.0"
__all__ = ["RegistrationResult", "apply_transform", "fit_landmarks", "register_surfaces",
           "validate_rigid", "register_images", "transform_image_geometry"]
