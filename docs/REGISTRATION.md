# Rigid multimodal registration

Registration is available in the study overview after importing two or more sources together.
Select the fixed source (reference), the moving source, and a method. The job opens a new derived
study. The parent study, its manifest, original files and simulations remain available.

## Methods

| Method | Input | Initialization | Report |
|---|---|---|---|
| Paired landmarks | At least three corresponding, non-collinear points for each source | Least-squares rigid fit (SVD, determinant +1) | Fitted-landmark FRE; independent validation TRE only if separate validation points are provided |
| Surface ICP | A reconstructed surface for each source representing corresponding anatomy | Optional paired landmarks or an API initial transform; otherwise centroid alignment | Trimmed, one-sided nearest-neighbour residual and sampled moving-point overlap |
| Intensity registration | Two scalar intensity volumes, e.g. CT and MR | Physical image centres, optional paired landmarks or an API initial transform | Mattes mutual information, geometric field-of-view overlap, optimizer stop condition |

All methods estimate a rigid transform: no scale, reflection or non-rigid deformation.
ICP is local; it needs a close starting pose and matching surfaces. Intensity registration is also
a local optimization. Optimization stopping and a small residual do not demonstrate anatomical accuracy.

## Coordinates and landmark input

Coordinates are **LPS millimetres in the currently open study**, not voxel indices or display coordinates.
The transform maps a moving point into the fixed frame:

`p_fixed = R @ p_moving + t`

The overview accepts this JSON in the landmark field:

```json
{
  "fixed": [[0,0,0], [20,0,0], [0,30,0], [0,0,15]],
  "moving": [[7,-4,3], [27,-4,3], [7,26,3], [7,-4,18]],
  "validation_fixed": [[3,5,7]],
  "validation_moving": [[10,1,10]]
}
```

The last two arrays are optional, paired validation landmarks. Fitted pairs cannot be reused as
validation pairs. The software cannot establish the independence or anatomical correctness of
user-supplied points. Without separate validation points, TRE is `null`, not zero.

FRE is the error on fitted landmarks; the ICP residual is an optimization quantity.
Neither is substituted for validation TRE. Mutual information has no millimetre units.

## API

`POST /api/v1/studies/{parent_study_id}/registrations` returns
`202 {"derived_study_id": "...", "job_id": "..."}`.

Example body (replace the two UUIDs with source ids from the parent manifest):

```json
{
  "method": "landmarks",
  "fixed_source_id": "00000000-0000-4000-8000-000000000001",
  "moving_source_id": "00000000-0000-4000-8000-000000000002",
  "fixed_landmarks_mm": [[0,0,0], [20,0,0], [0,30,0]],
  "moving_landmarks_mm": [[7,-4,3], [27,-4,3], [7,26,3]],
  "max_rms_mm": 5
}
```

For `surface_icp`, also supply `fixed_layer_id` and `moving_layer_id`.
For `mutual_information`, both sources must have kind `VOLUME`; label volumes are rejected.

Optional API fields: `initial_transform` (moving -> fixed, rigid 4x4), paired initial landmarks,
`validation_fixed_mm` / `validation_moving_mm`, `max_iterations` (1..1000, default 200),
`max_rms_mm` (default 5), `max_correspondence_mm` (ICP, default 20), and
`min_overlap` (default 0.25). Initial landmarks take precedence over `initial_transform`.
The RMS limit applies to the landmark/ICP residual, never to the dimensionless image objective.

Poll the normal job endpoint; cancel with `POST /api/v1/jobs/{job_id}/cancel`.
A succeeded job returns `result.study_id`, `result.parent_study_id` and `result.registration_id`.
No derived study is published on failure or cooperative cancellation.

All registration routes use the existing optional bearer-token protection.
The web header's **API access** control now supports that token for JSON requests, downloads and
multipart uploads. It is held in page memory and excluded from exported sessions.

## Derived data and provenance

* Only the selected moving source's reconstructed layers and label grids move. Related sources
  imported separately (for example a separate segmentation acquisition) must be registered separately.
* All layers in the derived study get new ids, preventing stale mesh reuse in the viewer.
* Original files are copied byte-for-byte with their SHA-256 prefixes and read-only mode. The copy
  consumes additional disk space; the derived study is independent of parent-file deletion.
* Moving GLB vertices change by the rigid matrix; vertex order and topology are preserved.
  Bounding boxes, layer transforms and provenance are updated.
* Label grids get a transformed origin and direction, preserving every voxel value and its spacing.
  They are not interpolated. The latest label-volume hash is recorded in registration provenance.
* Previous simulations stay on the parent. Start a new simulation on the derived alignment.
* `manifest.registrations` records the transform, source hashes, metrics, moved layer ids, warnings
  and parent id. Registration alignment is always `ESTIMATED`; a layer's acquisition/segmentation
  status still describes its source anatomy.
* Successive registrations compose transforms. Re-loaded native intensity volumes receive the
  accumulated transform before another image-registration job.

The derived study is published by one directory rename after all artifacts have been written.
Intermediate working directories are removed after failure/cancellation.

## Scope and verification

The implementation uses synthetic tests with known transforms, oblique image geometry, unchanged
label values, held-out landmarks, cancellation and repeated registrations. Browser tests exercise
a protected upload, registration, derived 3D viewing, token-free session export and return to the parent.

Image optimization downsamples grids to at most about 128 voxels per axis and uses a three-level
pyramid. The actual source/label grids keep their native samples. The optimization has a 120-second
deadline checked between iterations; input parsing and file copies are not hard-interruptible.
Intensity volumes are reloaded from immutable originals rather than maintained as another persistent cache.

This is research software. No independent patient scan or clinical outcome has been used to validate
registration accuracy. Non-rigid motion, robust global pose estimation, automated anatomical landmarks,
interactive 3D landmark picking, inverse-consistency assessment and calibrated registration uncertainty
remain future work.

Algorithm/library reference: [SimpleITK registration overview](https://simpleitk.readthedocs.io/en/latest/registrationOverview.html).
SimpleITK estimates a fixed-to-moving sampling transform; the API explicitly inverts it for moving geometry.
