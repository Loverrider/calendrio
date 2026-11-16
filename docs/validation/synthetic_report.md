# Synthetic validation report

**Synthetic phantom only.** This report verifies that the software is correct on analytic data whose ground truth is known by construction. It says **nothing about clinical accuracy**: the phantom is not anatomical, no patient data was used, and none of these numbers transfer to real scans. Research prototype, not a medical device.

Engine 0.1.0, seed 0, phantom [96, 112, 96] voxels at [1.5, 1.5, 1.5] mm. Regenerate with `.venv/bin/python scripts/validate_synthetic.py`.

## Segmentation of the reconstructed label volume vs ground truth

Ground truth: label 1 = hole-filled head minus bone, label 2 = skull shell + mandible. The CT is the noisy HU rendering of the same phantom; reconstruction is thresholding (skin > -300 HU, bone >= 300 HU) + largest component + hole filling. Dice / HD95 / ASSD on the voxel grid (mm).

| format | label | Dice | HD95 mm | ASSD mm | Hausdorff mm |
|---|---|---|---|---|---|
| nifti | 1 soft tissue (body minus bone) | 1.0000 | 0.00 | 0.000 | 0.00 |
| nifti | 2 bone (skull shell + mandible) | 1.0000 | 0.00 | 0.000 | 0.00 |
| nrrd | 1 soft tissue (body minus bone) | 1.0000 | 0.00 | 0.000 | 0.00 |
| nrrd | 2 bone (skull shell + mandible) | 1.0000 | 0.00 | 0.000 | 0.00 |
| metaimage | 1 soft tissue (body minus bone) | 1.0000 | 0.00 | 0.000 | 0.00 |
| metaimage | 2 bone (skull shell + mandible) | 1.0000 | 0.00 | 0.000 | 0.00 |
| dicom_series | 1 soft tissue (body minus bone) | 1.0000 | 0.00 | 0.000 | 0.00 |
| dicom_series | 2 bone (skull shell + mandible) | 1.0000 | 0.00 | 0.000 | 0.00 |
| nifti_partial_volume_3mm | 1 soft tissue (body minus bone) | 0.9663 | 3.00 | 0.741 | 4.24 |
| nifti_partial_volume_3mm | 2 bone (skull shell + mandible) | 0.9323 | 3.00 | 0.637 | 3.00 |

## Reconstructed surface vs ground-truth label surface (NIfTI path)

Point-to-surface distances, both directions (sampling-limited, slight over-estimate; see `fdt_validation.surface_distances`). The reconstruction smooths by half a voxel; the ground truth here is the raw marching-cubes surface of the label volume.

| surface | symmetric mean mm | HD95 mm | Hausdorff mm | sampling gap mm |
|---|---|---|---|---|
| bone | 0.265 | 0.634 | 1.039 | 1.33 |
| skin | 0.254 | 0.658 | 1.058 | 1.58 |

## One genioplasty run (default plan, phantom)

**linear_4mm_cropped**: converged=True, iterations=1, residual 1.7e-15, 21934 nodes / 115884 tets / 47349 free dofs, inverted elements before/after 0/0, min scaled Jacobian before 0.381, min detJ after 0.574, max skin displacement 5.17 mm for a 5.0 mm advance (6464 skin vertices outside the truncated domain).

**neo_hookean_6mm_cropped**: converged=True, iterations=13, residual 1.1e-13, 7175 nodes / 35736 tets / 14079 free dofs, inverted elements before/after 0/0, min scaled Jacobian before 0.437, min detJ after 0.772, max skin displacement 5.00 mm for a 5.0 mm advance (6464 skin vertices outside the truncated domain).

**Cropped vs whole-volume solution** (linear, 6 mm): free dofs 15606 -> 14079; max difference within the ROI 4.221 mm (p95 0.469; 1.5% of 3140 ROI skin points differ by > 1 mm: staircase-boundary outliers), over all skin points 4.221 mm, advance 5.0 mm. cropped and full meshes use different cell lattices, so part of the difference is discretisation.

## Limits of this report

* One analytic phantom, one noise seed: no variability across anatomies, scanners or pathologies.
* The ground truth shares assumptions with the thresholds (the phantom's HU values are exactly the ones the thresholds expect), so segmentation agreement is optimistic by construction.
* The FEM numbers show numerical health (convergence, no inversion), not agreement with real tissue.
* Solver wall times in the JSON are machine dependent and not reproducible.
