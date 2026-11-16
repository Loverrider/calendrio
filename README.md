# Facial digital twin (research prototype)

**Not a medical device. Not for clinical use. No clinical validation: everything here was exercised only on an analytic
SYNTHETIC head phantom.** See [docs/STATUS.md](docs/STATUS.md) for exactly what exists and what does not.

Upload imaging (DICOM series / NIfTI / NRRD / MetaImage / meshes) -> anatomical layers with provenance and data status
(MEASURED / SEGMENTED / ESTIMATED / MISSING) -> 3D multi-layer viewer -> one simulated procedure (genioplasty, finite-element
soft-tissue response, always labelled ESTIMATED) with a material-parameter ensemble map.

## Quick start

```bash
scripts/bootstrap.sh                          # uv venv + pinned deps + editable packages + web build (needs uv, node)
.venv/bin/python scripts/make_demo_data.py    # SYNTHETIC data in data/demo/ (DICOM zip, NIfTI, label NIfTI + sidecar)
scripts/run_demo.sh                           # http://127.0.0.1:8000  (API docs: /api/docs)
```
Open the page, upload `data/demo/phantom_ct_dicom.zip`, open the workspace, run the genioplasty simulation
(use `linear`; `neo_hookean` needs a coarser `target_edge_mm`, see the dof guard below).

## Architecture (text)

```
 browser  React + three.js (apps/web)  --HTTP /api/v1-->  fdt_api (FastAPI, one process)
                                                           |  job runner (ThreadPoolExecutor, JSON job records)
        upload (streamed, sha256, 0444 originals)          v
 FDT_DATA_DIR/studies/<id>/originals -> fdt_ingestion -> fdt_reconstruction -> manifest.json + layers/*.glb + labels/*.nii.gz
                                                           |
      simulation job: label volume -> fdt_planning (domain crop, rigid chin segment) -> fdt_biomechanics (tet mesh, FEM)
                      -> ensemble over material parameters -> deformed GLBs (_DISPLACEMENT, _UNCERTAINTY) + summary
 fdt_schema (pydantic contract)   fdt_validation (metrics)   docs/ARCHITECTURE.md (binding contract)
```

Packages: `packages/anatomical-schema`, `services/{ingestion,anatomical-reconstruction,biomechanics,surgical-planning,validation,api}`,
`apps/web`. Contract and storage layout: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tests, demo, validation

```bash
.venv/bin/python -m pytest packages services -q     # all python packages incl. the API
(cd apps/web && npm run typecheck && npm test -- --run && npm run build)
node tests/e2e/run.js                               # real browser (Playwright/Chromium) against the real stack
.venv/bin/python scripts/validate_synthetic.py      # writes docs/validation/synthetic_report.{json,md}
bash scripts/run_all_tests.sh                       # everything above
```

## Configuration (environment)

`FDT_DATA_DIR` (default `./data`), `FDT_MAX_UPLOAD_MB` (4096), `FDT_WORKERS` (simulation threads, 1), `FDT_MAX_DOFS` (free-dof
guard, 90000 linear / one third for neo-Hookean), `FDT_API_TOKEN` (optional shared bearer token), `FDT_CORS_ORIGIN`
(`http://localhost:5173`), `FDT_WEB_DIST` (built web app to serve).

## Things to know

* Single-process job runner, not a distributed queue; jobs interrupted by a restart are marked failed, not resumed.
* Simulations are rejected (never silently coarsened) when the estimated free dofs exceed the limit: raise `target_edge_mm`.
* The mesh is cropped to a sphere of `roi_radius + 60 mm` around the osteotomy with the artificial cut held fixed (warning in every result).
* Security: no encryption at rest, no user accounts, one optional shared token; `DELETE` is plain filesystem deletion.
* Docker files in `infra/` are **untested** (no docker daemon in the authoring sandbox).

## Screenshots (synthetic phantom)

![workspace](docs/screenshots/workspace-anatomical.png)
![transparent skin](docs/screenshots/transparent-skin.png)
![skeletal](docs/screenshots/skeletal.png)
![cross section](docs/screenshots/cross-section.png)
![displacement](docs/screenshots/displacement.png)
![uncertainty](docs/screenshots/uncertainty.png)
![before after](docs/screenshots/before-after.png)

Also: `intake.png`, `overview.png`. Synthetic validation: [docs/validation/synthetic_report.md](docs/validation/synthetic_report.md).
