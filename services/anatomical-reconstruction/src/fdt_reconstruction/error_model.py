"""Evidence-based surface-position uncertainty of the sub-voxel reconstruction.

The numbers below are the p95 symmetric surface distance (in units of the geometric-mean voxel size) MEASURED on the
analytic SYNTHETIC face phantom (fdt_ingestion.synthetic_face) with ``surface_method='subvoxel'`` for the acquisitions
listed in docs/modules/reconstruction.md (1 mm isotropic, 0.5x0.5x1.5 anisotropic, rotated direction; noise 20 HU; PSF
FWHM 1.2 voxel), taking the worst case of the configurations. They are re-measured by
``services/anatomical-reconstruction/benchmarks/accuracy.py``; this module only stores the result.
They are NOT validated on patient data: real scanners have different PSF/noise/artefacts."""
from __future__ import annotations

import math

from fdt_schema import Uncertainty

# p95 surface distance in voxel units (geometric-mean spacing), worst case over the measured acquisitions
K_P95_VOXELS = {"skin": 0.45, "bone": 0.60, "label": 0.90}
MEASURED_ON = "analytic synthetic face phantom, 1.0 mm iso / 0.5x0.5x1.5 mm / rotated, noise 20 HU, PSF FWHM 1.2 voxel"


def evidence_uncertainty(structure: str, spacing, binary_fallback: bool = False) -> Uncertainty:
    """Uncertainty of a sub-voxel surface: k95 x geometric-mean voxel size, never below 0.05 mm.
    ``structure`` in {'skin', 'bone', other -> bone coefficient}."""
    sx, sy, sz = (float(s) for s in spacing)
    h = (sx * sy * sz) ** (1.0 / 3.0)
    k = K_P95_VOXELS.get(structure, K_P95_VOXELS["bone"])
    val = max(k * h, 0.05)
    half_diag = 0.5 * math.sqrt(sx * sx + sy * sy + sz * sz)
    basis = (f"p95 surface distance measured on a SYNTHETIC analytic face phantom ({MEASURED_ON}): {k:.2f} voxel x "
             f"geometric-mean voxel size {h:.3g} mm = {val:.3g} mm (geometric bound from spacing, half voxel diagonal "
             f"= {half_diag:.3g} mm, is an upper reference). Synthetic-phantom derived, not validated on patients.")
    return Uncertainty(kind="surface_position", value_mm=float(val), basis=basis)
