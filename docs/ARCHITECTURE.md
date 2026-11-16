# Facial Digital Twin — Architecture contract (v0.1)

This file is the binding contract between modules. If code and this file disagree, fix one of them
in the same commit. Nothing here is clinically validated; see `docs/STATUS.md`.

## 1. Repository layout

```
apps/web/                              React + TypeScript + Three.js (Vite)
packages/anatomical-schema/            python pkg  fdt_schema          (pydantic models, enums)
services/ingestion/                    python pkg  fdt_ingestion       (format parsers, QC)
services/anatomical-reconstruction/    python pkg  fdt_reconstruction  (volume -> layers/meshes)
services/registration/                 python pkg  fdt_registration    (rigid landmarks / ICP / image registration)
services/biomechanics/                 python pkg  fdt_biomechanics    (FEM, mesh quality)
services/surgical-planning/            python pkg  fdt_planning        (procedure models)
services/validation/                   python pkg  fdt_validation      (metrics)
services/api/                          python pkg  fdt_api             (FastAPI, jobs, storage)
tests/                                 cross-package integration + e2e
docs/  infra/  scripts/
```

Every python package: `<dir>/pyproject.toml` (setuptools, src layout), `<dir>/src/<pkg>/`, `<dir>/tests/`.
One shared virtualenv at repo root: `.venv` (already created, third-party deps preinstalled).
Install a package with `uv pip install --python .venv/bin/python --no-deps -e <dir>`.
Run tests with `.venv/bin/python -m pytest <dir>/tests -q`.
`ENGINE_VERSION = "0.1.0"` lives in `fdt_schema` and is stamped on every provenance step.

## 2. Canonical space

* Canonical world frame: **LPS, millimetres** (DICOM/ITK convention: +x = patient Left, +y = Posterior, +z = Superior).
* Volumes keep their native grid; geometry is `spacing[3]` (mm), `origin[3]` (mm), `direction[3x3]` (ITK, columns = axis directions). Numpy arrays are indexed `[z, y, x]` (SimpleITK convention).
* NIfTI (RAS) is converted to LPS at read time (SimpleITK does this); the original affine is kept in metadata.
* Surface/tet meshes carry no frame. The source frame and unit are *declared* (sidecar JSON, see 3.3) or else **assumed LPS mm with a WARNING QC issue** (`MESH_FRAME_ASSUMED`, `MESH_UNIT_ASSUMED`). Never silently rescale.
* Every layer has `transform`: 4x4 row-major, native -> canonical LPS mm. Mesh artifacts served by the API are already in canonical LPS mm.
* The web viewer maps LPS to three.js with one root-node matrix (x_three = x_L, y_three = z_S, z_three = -y_P ... i.e. anterior faces the default camera). Data is never rewritten for display.

## 3. Data model (`fdt_schema`) — JSON shapes

Enums (string values exactly as written):

* `DataStatus`: `MEASURED | SEGMENTED | ESTIMATED | MISSING`
* `AnatomicalClass`: `SKELETAL | CARTILAGINOUS | MUSCULAR | SOFT_TISSUE | OTHER`
* `Representation`: `VOLUME | LABEL_VOLUME | SURFACE_MESH | TET_MESH | NONE`
* `AcquisitionMethod`: `CT | CBCT | MR | SURFACE_SCAN | SEGMENTATION_FILE | DERIVED | UNKNOWN`
* `Severity`: `INFO | WARNING | ERROR`
* `SourceFormat`: `DICOM | DICOM_SEG | NIFTI | NRRD | METAIMAGE | GLTF | OBJ | PLY | STL | VTK | MSH | JSON | ARCHIVE`

### 3.1 SourceRecord
```json
{"id": "uuid", "filename": "ct.nii.gz", "format": "NIFTI", "sha256": "…", "size_bytes": 123,
 "modality": "CT", "kind": "VOLUME|LABEL_VOLUME|SURFACE_MESH|TET_MESH|METADATA",
 "metadata": {"…format-specific, JSON-safe, PHI-filtered…": 0},
 "geometry": {"shape_zyx": [z,y,x], "spacing_mm": [x,y,z], "origin_mm": [x,y,z], "direction": [[…3x3…]],
              "anisotropy_ratio": 1.0} ,
 "frame_declared": "LPS|RAS|null", "unit_declared": "mm|m|cm|null",
 "member_files": ["for DICOM series / archives"], "warnings": ["…"]}
```
`geometry` is null for non-volumes.

### 3.2 Layer
```json
{"id": "uuid", "name": "Bone (unseparated)", "structure": "bone", "anatomical_class": "SKELETAL",
 "data_status": "SEGMENTED", "representation": "SURFACE_MESH", "acquisition_method": "CT",
 "source_ids": ["uuid"], "resolution_mm": [0.5,0.5,1.0], "transform": [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]],
 "provenance": [{"step": "threshold_segmentation", "engine": "fdt_reconstruction", "engine_version": "0.1.0",
                 "params": {"lower_hu": 300}, "input_sha256": ["…"], "timestamp": "ISO-8601 UTC"}],
 "biomechanical_properties": null,
 "uncertainty": {"kind": "surface_position", "value_mm": 0.5, "basis": "half voxel diagonal; not validated"},
 "adjacent_layer_ids": [], 
 "geometry_stats": {"n_vertices": 0, "n_faces": 0, "bbox_min_mm": [..], "bbox_max_mm": [..],
                    "surface_area_mm2": 0, "volume_mm3": null, "watertight": false},
 "artifact": "layers/<layer_id>.glb", "notes": []}
```
`MISSING` layers have `representation: "NONE"`, `artifact: null`, `geometry_stats: null`.
`biomechanical_properties` when present: `{"model": "neo_hookean", "params": {...}, "basis": "LITERATURE|MEASURED", "reference": "citation", "patient_specific": false}`.

### 3.3 Mesh sidecar JSON
A JSON source may declare for other files: `{"fdt_sidecar": 1, "files": {"skin.stl": {"structure": "skin", "anatomical_class": "SOFT_TISSUE", "frame": "LPS", "unit": "mm", "acquisition_method": "SURFACE_SCAN", "data_status": "MEASURED"}}, "labels": {"seg.nii.gz": {"1": {"structure": "mandible", "anatomical_class": "SKELETAL"}}}, "landmarks": {...}, "measurements": {...}}`.
A JSON without `fdt_sidecar` is stored as opaque metadata (kind `METADATA`).

### 3.4 StudyManifest
```json
{"schema_version": "0.1", "engine_version": "0.1.0", "study_id": "uuid", "created_at": "ISO",
 "sources": [SourceRecord], "layers": [Layer],
 "qc": {"issues": [{"severity": "WARNING", "code": "ANISOTROPIC_VOXELS", "message": "…", "source_id": null, "layer_id": null}]},
 "simulations": [SimulationSummary], "registrations": [RegistrationSummary]}
```

## 4. Python interfaces between packages

As built (the code is authoritative; tests in each package pin these signatures).

```python
# fdt_ingestion
ingest_paths(paths: list[Path], workdir: Path) -> IngestionResult
#   .sources: list[SourceRecord]; .volumes: dict[source_id, LoadedVolume]; .meshes: dict[source_id, LoadedMesh]
#   .issues: list[QCIssue]; .sidecars: list[dict]; .workdir. Never raises on a bad file: emits an ERROR issue and continues.
#   Paths may be files or directories (walked recursively, relative sub-paths kept as display names); archives are expanded
#   (zip/tar, depth <= 3) into workdir/extracted.
# LoadedVolume: array (np.ndarray zyx), spacing (x,y,z), origin (x,y,z), direction (3x3 ndarray), is_label, label_names: dict[int,str]|None,
#               label_info: dict[int, dict] (sidecar entries), modality, source_id
# LoadedMesh:   vertices (N,3 float64), faces (M,3)|None, cells_tet (K,4)|None, point_data: dict[str, ndarray],
#               cell_data: NESTED {"triangle": {name: array}, "tetra": {name: array}}, name, declared (sidecar entry),
#               unit_scale_applied (declared unit already converted to mm at load time), source_id

# fdt_reconstruction
reconstruct(result: IngestionResult, out_dir: Path, config: ReconstructionConfig | None = None) -> tuple[list[Layer], list[QCIssue]]
#   writes out_dir/layers/<layer_id>.glb (canonical LPS mm) and out_dir/labels/<source_id>.nii.gz (uint8; CT: 0 bg, 1 soft tissue
#   = body incl. bone voxels reassigned to 2, 2 bone; MR: 0/1; label files: their own ids). The label volume path, its sha256 and
#   the label map are recorded in the provenance params of every layer made from it: {"label_volume", "label_volume_sha256",
#   "label_map", "layer_label_ids" | "label_id"}. The returned issues are the RECONSTRUCTION issues only; the manifest QC is
#   ingestion issues + reconstruction issues (the API merges them).
#   ReconstructionConfig: skin_threshold_hu=-300, bone_threshold_hu=300, min_component_mm3, smoothing_mm, max_faces (no silent decimation).

# fdt_biomechanics  (no dependency on ingestion/reconstruction; numpy in, numpy out)
build_tet_mesh_from_labels(labels_zyx, spacing, origin, direction, label_ids: list[int], target_edge_mm: float) -> TetMesh
#   voxel-conforming staircase mesh (majority vote on a coarse grid, 6-tet Kuhn split, largest face-connected component).
#   TetMesh: nodes (N,3 LPS mm), tets (K,4) positively oriented, cell_label (K,), info; .nodes_of_label(l), .boundary_faces(), .stats()
check_mesh_quality(nodes, tets) -> MeshQualityReport          # n_inverted, min_scaled_jacobian, aspect ratio, ...
solve_static(mesh, materials: dict[label_int, Material], dirichlet: dict[node_idx -> (3,) displacement], options: SolverOptions) -> SolveResult
#   Dirichlet data: a NaN component means "that component is FREE" (e.g. symmetry planes); fully prescribed nodes/tets are
#   removed from the unknowns. Models: linear, neo_hookean, mooney_rivlin (Newton + load stepping + line search).
#   SolveResult: displacement (N,3), converged, iterations, residual_history, final_residual, min_detJ, quality_after,
#   n_inverted_after, n_free_dofs, warnings, wall_time_s, .valid, .raise_if_invalid()
interpolate_displacement(mesh, displacement, points (P,3)) -> (P,3), inside_mask (P,)

# fdt_planning
GenioplastyPlan(plane_point_mm, plane_normal, translation_mm, rotation_deg, roi_radius_mm, basis)   # dataclass with guards (|t| <= 20 mm, |rot| <= 30 deg)
default_genioplasty_plan(labels_zyx, geometry, bone_label) -> DefaultPlan   # .plan | None, .reason, .rationale, .available, .to_dict()
simulate_genioplasty(labels_zyx, geometry, bone_label, soft_label, plan, materials=None, options=None, surface_points=None,
                     target_edge_mm=4.0, material_model="neo_hookean", raise_on_failure=False,
                     domain_margin_mm: float | None = 60.0) -> ProcedureResult
#   geometry: dict/obj with spacing[_mm], origin[_mm], direction. materials: {"bone": Material, "soft": Material} (or keyed by the
#   integer labels); None = literature defaults. ProcedureResult: .solve (SolveResult), .displacement_at_points, .inside_mask,
#   .rigid_displacement_at(points) -> (disp, moved_mask), .raise_if_invalid(), .domain, .n_points_outside_domain, .n_free_dofs, .to_dict().
#   prepare_genioplasty(...)/solve_prepared(problem, materials, options, surface_points, material_model) split meshing from solving
#   (one mesh can be re-solved); estimate_free_dofs(problem) -> int is the pre-solve size estimate used by the API guard.
#   domain_margin_mm: the mesh is restricted to the voxel-index box containing the sphere (plane_point, roi_radius_mm + margin);
#   nodes on crop faces interior to the original volume are fixed (zero Dirichlet) and reported in result.domain
#   ("n_artificially_fixed_nodes", index box, cropped origin); surface points beyond a cut face get zero displacement and are
#   counted in n_points_outside_domain. None = whole volume.
run_material_ensemble(labels_zyx, geometry, bone_label, soft_label, plan, surface_points, n_samples=20, seed=0, model="neo_hookean",
                      options=None, target_edge_mm=4.0, ..., domain_margin_mm=60.0, problem=None, progress=None) -> EnsembleResult
#   EnsembleResult: mean_displacement (P,3), std_magnitude/p5_magnitude/p95_magnitude (P,), converged, sampled_params, max_std_mm.
#   E ~ log-normal, nu ~ U(0.35, 0.45). With prescribed bone motion and one homogeneous soft material E cancels out of the
#   displacement: the spread is driven by nu only (documented limitation). `progress(i, n)` is called before each sample
#   (the API uses it for cooperative cancellation).

# fdt_validation
dice(a, b), hd95(a, b, spacing), hausdorff, average_symmetric_surface_distance, surface_distances(va, fa, vb, fb) -> SurfaceDistanceReport,
target_registration_error(p, q), landmark_errors(...), interval_coverage(...)
```

## 5. HTTP API (`fdt_api`, prefix `/api/v1`)

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/health` | – | `{"status":"ok","engine_version":"0.1.0"}` |
| POST | `/studies` | multipart, field `files` repeated | `202 {"study_id","job_id"}` |
| GET | `/studies` | – | `[{"study_id","created_at","n_sources","n_layers","status"}]` |
| GET | `/studies/{study_id}` | – | `StudyManifest` (404 until ingestion job finished → use job) |
| DELETE | `/studies/{study_id}` | – | `204` |
| GET | `/jobs/{job_id}` | – | `{"job_id","kind":"ingestion|simulation","status":"queued|running|succeeded|failed|cancelled","progress":0.0-1.0,"stage":"text","error":null,"result":{…}}` |
| POST | `/jobs/{job_id}/cancel` | – | job |
| GET | `/studies/{study_id}/layers/{layer_id}/mesh` | – | `model/gltf-binary` (canonical LPS mm, single mesh primitive) |
| GET | `/studies/{study_id}/procedures/genioplasty/defaults` | – | `{"available":bool,"reason":str|null,"plan":{GenioplastyPlan}|null,"basis":"HEURISTIC_UNREVIEWED"}` |
| POST | `/studies/{study_id}/simulations` | `{"procedure":"genioplasty","plan":{"plane_point_mm":[x,y,z],"plane_normal":[x,y,z],"translation_mm":[x,y,z],"rotation_deg":[rx,ry,rz],"roi_radius_mm":40},"material_model":"linear|neo_hookean","ensemble_samples":0,"target_edge_mm":4.0}` | `202 {"simulation_id","job_id"}` |
| GET | `/studies/{study_id}/simulations/{simulation_id}` | – | `SimulationSummary` |
| GET | `/studies/{study_id}/simulations/{simulation_id}/layers/{layer_id}/mesh` | – | GLB, deformed |

Request: `"domain_margin_mm"` (optional, default 60, `null` = mesh the whole volume, 0..500) is also accepted; `ensemble_samples` 0..64;
`target_edge_mm` 0.5..30; the plan may carry extra keys (e.g. `basis`), which are ignored. Plan guards of `fdt_planning` -> 422.

`SimulationSummary`:
```json
{"simulation_id":"uuid","procedure":"genioplasty","plan":{…},"status":"succeeded|failed","created_at":"ISO",
 "engine_version":"0.1.0","material_model":"neo_hookean",
 "materials":[{"label":"soft_tissue","model":"neo_hookean","params":{"young_modulus_kpa":…,"poisson_ratio":…},"basis":"LITERATURE","reference":"…","patient_specific":false}],
 "solver":{"converged":true,"iterations":7,"final_residual":1e-9,"n_nodes":0,"n_tets":0,"wall_time_s":0},
 "quality":{"inverted_elements_before":0,"inverted_elements_after":0,"min_detJ_after":0.4,"min_scaled_jacobian_before":0.5},
 "deformed_layer_ids":["layer ids for which a deformed mesh exists"],
 "displacement_stats_mm":{"max":0,"mean":0,"p95":0},
 "ensemble":{"n_samples":0,"max_std_mm":null} ,
 "data_status":"ESTIMATED","warnings":["Not clinically validated", "…"]}
```

Added to the summary (optional, backwards compatible): `solver.n_free_dofs` and `domain` (the computational-domain crop record).
A failed simulation also gets a `summary.json` (`status: "failed"`, `deformed_layer_ids: []`, the reason in `warnings`) which
`GET .../simulations/{id}` returns; only succeeded simulations are appended to the manifest. The deformed-mesh endpoint is 404 for them.

Deformed GLB contract: same vertex count/order/faces as the original layer mesh; `POSITION` = deformed position (LPS mm);
custom vertex attributes `_DISPLACEMENT` (VEC3 float32, mm) and, when `ensemble_samples > 0`, `_UNCERTAINTY` (SCALAR float32, per-vertex std of displacement magnitude, mm).
three.js exposes them as `geometry.attributes._displacement` / `_uncertainty`.

Errors: JSON `{"detail": "message"}` with proper 4xx/5xx codes. CORS only for the dev origin (`FDT_CORS_ORIGIN`, default
`http://localhost:5173`). Ids in paths must be UUIDs (otherwise 404/422). Behaviour as built:

* `POST /studies` streams the multipart body to disk (413 over `FDT_MAX_UPLOAD_MB`, default 4096; 415/400 for malformed bodies).
  Filenames are sanitised (relative sub-paths kept, `..`/absolute/control chars removed).
* `GET /studies/{id}` is 404 until the ingestion job has finished. `GET /studies` status is `ready | processing | failed`.
* Job `result`: ingestion `{"study_id","n_sources","n_layers"}`, simulation `{"simulation_id","study_id","total_wall_time_s"}`.
  Stages: `uploading, ingesting, reconstructing, writing manifest` / `meshing, solving (N free dofs, model), ensemble k/n, exporting`.
* `POST /jobs/{id}/cancel`: queued jobs cancel immediately; running jobs stop at the next stage / ensemble-sample check (a single
  solve is not interruptible). Jobs left queued/running by a previous process are marked `failed` ("interrupted by restart").
* `POST /simulations`: 404 unknown study, 409 ingestion unfinished or genioplasty unavailable, 422 invalid body/plan. The job fails
  (never publishes a mesh) on: empty/whole-bone segment, plane far from the bone/image, non-convergence, inverted elements, and when the
  estimated free dofs exceed `FDT_MAX_DOFS` (default 90000 linear; one third of it for neo-Hookean = 30000): the message asks for a larger
  `target_edge_mm`; the mesh is never coarsened silently.
* Defaults response additionally carries `rationale`; the plan has no `basis` key (it is in the top-level `basis`).
* `FDT_API_TOKEN` (optional): every `/api` route except `/health` then requires `Authorization: Bearer <token>` (401). One shared token,
  NOT user authentication. The web header's API access control sends it on JSON, mesh and multipart requests; it stays in memory and is excluded from session exports.
* Security headers on all responses; audit log JSON lines in `<study>/audit.log` and the global `<data>/audit.log` (the global log
  survives study deletion). `DELETE` is filesystem deletion, not cryptographic erase. No encryption at rest, no multi-user isolation.
* If `apps/web/dist` (or `FDT_WEB_DIST`) exists it is served at `/` with SPA fallback; OpenAPI docs at `/api/docs`.

Storage (filesystem, `FDT_DATA_DIR`, default `./data`):
`studies/<study_id>/originals/<sha256>_<flat filename>` (written once, chmod 0444, never modified; `/` of folder uploads becomes `__`,
the original relative path is kept in `study.json` -> `files`; re-verified against the sha256 prefix at the start of every ingestion),
`…/study.json`, `…/manifest.json`, `…/layers/*.glb`, `…/labels/*.nii.gz`, `…/simulations/<simulation_id>/{summary.json,layers/*.glb}`,
`…/audit.log` (JSON lines); `jobs/<job_id>.json` (job records) and `audit.log` (global) directly under `FDT_DATA_DIR`.

## 5.1 Rigid registration extension

`fdt_registration` adds landmark fitting, trimmed surface ICP and SimpleITK intensity registration.
Every returned 4x4 transform actively maps moving -> fixed **LPS mm**, with determinant +1 and no scale.
The SimpleITK sampling transform (fixed -> moving) is inverted explicitly.

`POST /studies/{study_id}/registrations` -> `202 {"derived_study_id", "job_id"}`.
Request, metrics, limits and the Python-facing algorithm behaviour: [REGISTRATION.md](REGISTRATION.md).

`JobOut.kind` additionally accepts `registration`. Registration jobs use the simulation worker pool.
The result is a new study published atomically after successful export. No parent artifact is changed.
Its originals are independent, read-only byte copies. The derived study has new layer ids, transformed
moving-source meshes/label-grid geometry and a SHA-256 provenance step; simulations remain on the parent.

`StudyManifest.registrations` is an optional/backwards-compatible list (default empty) of
`RegistrationSummary`: registration id, parent study id, fixed/moving source ids, method,
`matrix_moving_to_fixed_lps`, iterations, metrics, input SHA-256 hashes, moved layer ids,
`data_status: "ESTIMATED"`, warnings, timestamp and engine version.
Successive transforms compose; previous registration records refer to the current derived layer ids.

A layer's acquisition/segmentation status describes source anatomy; the registration transform is
independently labelled ESTIMATED in its provenance, notes, manifest record and UI. FRE, trimmed
nearest-neighbour residual and independently supplied validation TRE are distinct quantities.
TRE is null without validation points. Failed/cancelled jobs publish no derived study.

For registered label grids, origin/direction change rigidly without resampling voxel values.
The latest provenance step containing label-volume information is authoritative for downstream planning.
The parent study retains the previous label artifact and its original provenance.

## 6. Non-negotiables enforced in code

* No layer is created without a source that supports it. Thresholded bone from CT is one `bone` layer, not a guessed skull/mandible split.
* Every derived artifact records `data_status` and a provenance chain ending at source sha256.
* Simulation outputs are always `ESTIMATED`, carry literature-parameter disclaimers, and fail loudly (job `failed`) on non-convergence or inverted elements — never return a silently broken mesh.
* Tests are never deleted or skipped to get green.
