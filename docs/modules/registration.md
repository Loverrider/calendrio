# Module: fdt_registration

Package `services/registration` (`fdt_registration`). Two layers live in one package; read
[`docs/REGISTRATION.md`](../REGISTRATION.md) for the rigid workflow that the API/web viewer expose today.
Nothing here is clinically validated: all outputs are `ESTIMATED` alignments.

| Layer | Modules | Convention | Used by |
|---|---|---|---|
| Workflow (frozen) | `rigid.py`, `images.py` | 4x4 **moving -> fixed**: `p_fixed = R p_moving + t` | `fdt_api.registration`, web `RegistrationPanel` |
| Engine | `transform.py`, `geometry.py`, `landmarks.py`, `surface.py`, `intensity.py`, `apply.py`, `qc.py`, `viz.py` | `Transform`: **fixed -> moving** (ITK resampling convention) | `scripts/real_data_report.py`, future API integration |

The workflow layer shares the engine's Kabsch SVD (`landmarks._kabsch`) and ITK matrix probe (`intensity._matrix_of`); its
trimmed point-to-point ICP is deliberately left as is (the engine's point-to-plane ICP has different failure semantics: it
returns a verdict instead of raising, so it is exported separately as `register_surfaces_icp`).

## Top-level names

| Workflow layer (unchanged) | Engine layer |
|---|---|
| `RegistrationResult`, `apply_transform`, `fit_landmarks`, `register_surfaces`, `validate_rigid`, `register_images`, `transform_image_geometry` | `Transform`, `DisplacementField`, `GridSpec`, `Volume`, `as_volume`, `make_provenance`, `IntensityRegistrationResult` (was `RegistrationResult`), `register_intensity`, `register_bspline`, `set_max_threads`, `fit_landmark_transform` (was `fit_landmarks`), `fiducial_registration_error`, `leave_one_out_tre`, `check_landmark_set`, `LandmarkCheck`, `register_surfaces_icp` (was `register_surfaces`), `SurfaceRegistrationResult`, `surface_distance_per_vertex`, `resample_volume`, `transform_points`, `transform_mesh_vertices`, `transform_landmarks`, `assess_registration`, `RegistrationReport`, `QCThresholds`, `apply_checked`, `resample_checked`, `fuse`, `jacobian_stats`, `local_deformation`, `checkerboard`, `absolute_difference`, `jacobian_volume`, `RegistrationError`, `RegistrationBlockedError`, `NonLinearTransformError` |

## Transform convention and the mapping to the workflow layer

`Transform` maps FIXED-frame points to MOVING-frame points (`x_moving = T(x_fixed)`, LPS mm), exactly what ITK resampling needs:
the moving image is sampled at `T(x_fixed)` for every fixed voxel. The API's rigid matrix is the opposite way
(`p_fixed = R p_moving + t`), i.e. **the inverse**:

```python
M_mf = result.matrix                                    # workflow / API: moving -> fixed, 4x4
T = Transform.from_moving_to_fixed_matrix(M_mf)         # engine: fixed -> moving
T.to_moving_to_fixed_matrix()                           # back (exact inverse)
```

Worked example. Moving scan = fixed scan shifted by +10 mm in x (a feature at x=30 in the fixed frame is at x=40 in the moving frame).
Engine: `T = Transform.rigid(t=[10,0,0])`; `T.apply_to_points([[30,0,0]])` -> `[[40,0,0]]` (fixed -> moving, default direction);
`T.apply_to_points([[40,0,0]], direction="moving_to_fixed")` -> `[[30,0,0]]`. Workflow: `apply_transform([[40,0,0]], M_mf)` with
`M_mf = T.to_moving_to_fixed_matrix()` (translation -10) -> `[[30,0,0]]`. To bring a moving mesh/landmarks into the fixed frame use
`transform_mesh_vertices` / `transform_landmarks` (default `moving_to_fixed`). Pinned by `test_workflow_convention_conversion_both_ways`.

## Public API (engine)

```python
Transform(kind, matrix=|bspline=|field=|children=, provenance=)         # kinds: rigid similarity affine bspline displacement composite
Transform.identity() / .rigid(R=None, t=None, rotvec_deg=None) / .similarity(scale, R, t) / .affine(A, t) / .from_matrix(M, kind=None)
Transform.from_field(array_or_DisplacementField, grid=None) / .from_bspline_sitk(tx) / .chain(*ts)   # chain: first argument applied first
T.apply_to_points(points, direction="fixed_to_moving" | "moving_to_fixed") -> (n,3)
T.inverse(grid=None) -> Transform      # linear: exact; deformable: dense field, provenance["inverse_error_mm"] reports max/mean residual
T.compose(other) -> Transform          # result(x) = T(other(x))
T.to_matrix() -> 4x4 (raises NonLinearTransformError for deformable) ; T.to_displacement_field(grid) -> DisplacementField
T.to_dict()/to_json()/from_json() ; T.save(path) / Transform.load(path)   # .json lossless; .tfm/.h5 = ITK files (no provenance)
T.to_sitk() / Transform.from_sitk(tx) ; T.digest() ; T.to_moving_to_fixed_matrix() / Transform.from_moving_to_fixed_matrix(M)
make_provenance(method, params=None, inputs_sha256=None, **extra) -> dict   # method, params, engine, engine_version, inputs_sha256, timestamp

register_intensity(fixed, moving, *, mode="rigid"|"similarity"|"affine", metric="mattes_mi"|"correlation"|"mean_squares",
    init="geometry"|"moments"|"identity"|"transform"|"landmarks", initial_transform=None, landmarks=None, fixed_mask=None, moving_mask=None,
    shrink_factors=(4,2,1), smoothing_sigmas=(2,1,0), optimizer="gd"|"gdls"|"lbfgsb", iterations=150, sampling="random", sampling_fraction=0.25,
    seed=12345, multi_start=False, start_angles_deg=(20,), max_starts=7, inputs_sha256=None) -> IntensityRegistrationResult
register_bspline(fixed, moving, *, initial=None, metric="mattes_mi", mesh_sizes=(2,4,8), optimizer="gd", iterations=60, smooth_sigma_mm=0.0, ...) -> IntensityRegistrationResult
fit_landmark_transform(fixed, moving, mode="rigid"|"similarity"|"affine", weights=None) -> Transform
fiducial_registration_error(T, fixed, moving) -> dict ; leave_one_out_tre(fixed, moving, mode) -> dict
check_landmark_set(fixed, moving, mode, names=None, pairs=None, fre_tol_mm=2.0) -> LandmarkCheck   # OUTLIER | MIRRORED | SWAPPED_PAIRS | COPLANAR | TOO_FEW | INCONSISTENT
register_surfaces_icp(fixed_v, fixed_f, moving_v, moving_f, *, initial=None, trim_fraction=0.9, multi_start=True, ...) -> SurfaceRegistrationResult   # verdict ACCEPT/REVIEW/BLOCK
resample_volume(moving, grid, T, interpolation="linear"|"nearest"|"bspline", default_value=0) -> Volume ; transform_mesh_vertices / transform_landmarks / transform_points
assess_registration(T, fixed=None, moving=None, *, result=None, initial=None, bone_mask=None, landmarks=(f,m), surfaces=(fv,ff,mv,mf),
    rigid_anatomy=False, allow_scaling=False, thresholds=QCThresholds()) -> RegistrationReport    # .verdict, .reasons[], .sections
apply_checked(T, report, override_reason=None) -> Transform ; resample_checked(...) ; fuse(fixed, moving, T, report, mode=..., override_reason=None)
checkerboard(fixed, moved, tiles) / absolute_difference / jacobian_volume(T, grid) / surface_distance_per_vertex(vertices, target_v, target_f)
```

Optimiser notes: ITK's LBFGSB cannot change the parameter count, so multi-level B-spline refinement uses `gd`/`gdls`; `lbfgsb`
is limited to a single mesh size. Metric sampling is seeded (`seed`); results repeat to ~1e-9 with the same thread count.
SimpleITK offers no explicit bending-energy penalty: regularisation is the coarse-to-fine control grid, optional post-hoc Gaussian
smoothing (`smooth_sigma_mm`), and QC reports the bending energy and Jacobian statistics.

## QC verdict and thresholds (`QCThresholds`; none clinically validated)

Verdict = worst severity of the reasons (`INFO` < `REVIEW` < `BLOCK`); `reasons[*].code` is machine-readable.

| Check | REVIEW | BLOCK | Rationale |
|---|---|---|---|
| Rigid anatomy: singular values of the linear part | deviation > 0.01 | > 0.02 (unless `allow_scaling`) | same bone, same patient: scanner voxel-size calibration errors are < 1 %; 2 % is already larger than any real change |
| Reflection / singular linear part (det <= 0) | - | always | mirrored anatomy is never a valid registration |
| Linear scale when scaling is allowed | outside 0.85-1.15 | outside 0.6-1.6 | adult head size varies by far less; larger factors indicate a failed fit |
| Rotation angle | > 25 deg | > 60 deg | patient positioning differences; larger is almost always a wrong local optimum |
| Overlap of fixed grid inside moving volume | < 50 % | < 10 % | fields of view must overlap for the metric to mean anything |
| Jacobian determinant (deformable) | any det <= 0, min < 0.25 or max > 4 | > 0.01 % of voxels det <= 0 | folding = non-invertible, anatomically impossible mapping |
| Non-global displacement (max - median shift) | > 30 mm | > 80 mm | beyond plausible soft-tissue motion/surgical change |
| Bone mask: principal stretches of I + grad(u) outside 1 +- 0.03 | > 2 % of (1-voxel-eroded) bone voxels | > 10 % | bone is near-rigid; 3 % absorbs finite-difference/registration noise, real bone strain is << 1 % |
| NMI(after) - NMI(shifted copies) | < 0.02 | - | detects unrelated images / failed registration (null from +-25 % FOV shifts) |
| Foreground Dice | < 0.80 | - | auto multi-Otsu foreground unless masks are given |
| Landmark TRE (mean) | > 2 mm | > 5 mm | user-supplied independent landmarks only |
| Surface RMS (symmetric) | > 1 mm | > 5 mm | |

`apply_checked`, `resample_checked` and `fuse` raise `RegistrationBlockedError` on BLOCK unless `override_reason` (>= 10 characters) is
given; it is stored in `provenance["qc"]["override_reason"]`. A report is bound to its transform by `Transform.digest()`; a report for
another transform is rejected. The unchecked primitives (`resample_volume`, ...) exist for pipelines that do their own gating.

## Limitations

* Intensity registration is a local optimisation (multi-start is bounded: identity plus +-angle about each axis); B-spline registration needs
  textured images (a flat phantom does not constrain it) and is slow without a GPU (tens of seconds for 40^3 voxels).
* `inverse()` of a deformable transform is numerical, defined on one grid, identity outside it.
* The QC thresholds are engineering defaults, not validated against patient data; a verdict of ACCEPT is not an accuracy claim.
* Foreground Dice/NMI-null use automatic thresholds that can fail on CBCT with strong artefacts; pass masks.
* No explicit bending-energy penalty, no symmetric/inverse-consistent deformable registration, no uncertainty calibration.
* Real-data evaluation (n = 1 public pair): see `docs/validation/real_data_report.md`.

## What an API integration step would need (not done here)

`services/api/src/fdt_api/registration.py` currently calls only the seven workflow names and stores `matrix_moving_to_fixed_lps`.
To expose affine/deformable registration and the verdict: (1) new `method` values `intensity_affine` / `intensity_bspline` in `RegistrationBody`
calling `register_intensity` / `register_bspline` on the accumulated-geometry images and returning an `IntensityRegistrationResult`;
(2) always call `assess_registration(result.transform, fixed, moving, result=..., bone_mask=<from the bone label volume>, rigid_anatomy=...)`
and store `report.to_dict()` (verdict, reasons) in `manifest.registrations`, plus the `Transform.to_json()` (it carries provenance);
(3) fail the job (or publish nothing) on `BLOCK` unless the request carries an explicit `override_reason`, mirrored in the web panel;
(4) deformable results cannot be applied by `transform_image_geometry` (geometry-only, rigid): moved layers need `transform_mesh_vertices`
(`moving_to_fixed`, numerical inverse) and label grids need `resample_volume(..., "nearest")`, i.e. voxel values change, so the "labels are not interpolated"
statement in `docs/REGISTRATION.md` must be qualified; (5) accumulated transforms become `Transform.chain(...)` instead of a 4x4 product, and the
`validate_rigid` guards must not be applied to them; (6) the web panel needs a verdict/reasons display and the REVIEW acknowledgement.
