# Facial Digital Twin — Architecture contract (v0.1)

This file is the binding contract between modules. If code and this file disagree, fix one of them
in the same commit. Nothing here is clinically validated; see `docs/STATUS.md`.

## 1. Repository layout

```
apps/web/                              React + TypeScript + Three.js (Vite)
packages/anatomical-schema/            python pkg  fdt_schema          (pydantic models, enums)
services/ingestion/                    python pkg  fdt_ingestion       (format parsers, QC)
services/anatomical-reconstruction/    python pkg  fdt_reconstruction  (volume -> layers/meshes)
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
 "simulations": [SimulationSummary]}
```

## 4. Python interfaces between packages

```python
# fdt_ingestion
ingest_paths(paths: list[Path], workdir: Path) -> IngestionResult
#   .sources: list[SourceRecord]; .volumes: dict[source_id, LoadedVolume]; .meshes: dict[source_id, LoadedMesh]
#   .issues: list[QCIssue]; never raises on a bad file: emits ERROR issue and continues.
# LoadedVolume: array (np.ndarray zyx), spacing, origin, direction, is_label: bool, label_names: dict[int,str]|None
# LoadedMesh:   vertices (N,3 float64, native units/frame), faces (M,3)|None, cells_tet (K,4)|None, point_data, cell_data

# fdt_reconstruction
reconstruct(result: IngestionResult, out_dir: Path) -> tuple[list[Layer], list[QCIssue]]
#   writes out_dir/layers/<layer_id>.glb (canonical LPS mm) and, for volumes it segments,
#   out_dir/labels/<source_id>.nii.gz (uint8 label volume) + returns label map in layer provenance params.

# fdt_biomechanics  (no dependency on ingestion/reconstruction; numpy in, numpy out)
build_tet_mesh_from_labels(labels_zyx, spacing, origin, direction, label_ids: list[int], target_edge_mm: float) -> TetMesh
#   TetMesh: nodes (N,3 LPS mm), tets (K,4), cell_label (K,), 
check_mesh_quality(nodes, tets) -> MeshQualityReport          # inverted elements, min scaled Jacobian, aspect ratio
solve_static(mesh, materials: dict[label, Material], dirichlet: dict[node_idx -> (3,) displacement],
             options: SolverOptions) -> SolveResult
#   SolveResult: displacement (N,3), converged: bool, iterations, residual_history, min_detJ, quality_after, warnings
interpolate_displacement(mesh, displacement, points (P,3)) -> (P,3), inside_mask (P,)

# fdt_planning
GenioplastyPlan(plane_point_mm, plane_normal, translation_mm, rotation_deg, roi_radius_mm)
simulate_genioplasty(labels_zyx, geometry, bone_label, soft_label, plan, materials, options,
                     surface_points) -> ProcedureResult   # incl. moved-bone node set, displacement at surface_points
run_material_ensemble(..., n_samples, seed) -> EnsembleResult  # mean, std, p5/p95 per surface point

# fdt_validation
dice(a, b), hd95(a, b, spacing), surface_distances(mesh_a, mesh_b), target_registration_error(p, q), landmark_errors(...)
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

Deformed GLB contract: same vertex count/order/faces as the original layer mesh; `POSITION` = deformed position (LPS mm);
custom vertex attributes `_DISPLACEMENT` (VEC3 float32, mm) and, when `ensemble_samples > 0`, `_UNCERTAINTY` (SCALAR float32, per-vertex std of displacement magnitude, mm).
three.js exposes them as `geometry.attributes._displacement` / `_uncertainty`.

Errors: JSON `{"detail": "message"}` with proper 4xx/5xx codes. CORS open for `http://localhost:5173` in dev.

Storage (filesystem, `FDT_DATA_DIR`, default `./data`):
`studies/<study_id>/originals/<sha256>_<filename>` (written once, chmod 0444, never modified),
`…/manifest.json`, `…/layers/*.glb`, `…/labels/*.nii.gz`, `…/simulations/<simulation_id>/{summary.json,layers/*.glb}`, `…/audit.log` (JSON lines).

## 6. Non-negotiables enforced in code

* No layer is created without a source that supports it. Thresholded bone from CT is one `bone` layer, not a guessed skull/mandible split.
* Every derived artifact records `data_status` and a provenance chain ending at source sha256.
* Simulation outputs are always `ESTIMATED`, carry literature-parameter disclaimers, and fail loudly (job `failed`) on non-convergence or inverted elements — never return a silently broken mesh.
* Tests are never deleted or skipped to get green.
