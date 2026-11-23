# Parted

Parted ricostruisce una testa 3D da una foto frontale e due profili per provare il Middle Part con taper.
Il browser elabora le immagini sul dispositivo e mostra un modello ruotabile a 360° con zoom animato.
La sezione **Analisi capelli** suggerisce un tipo da 1A a 4C a partire da una foto di una ciocca isolata.
Tipo e spessore del fusto modificano la geometria del taglio.

```powershell
cd apps/web
npm ci
npm run build
npm run preview -- --host 127.0.0.1 --port 4173 --strictPort
```

Apri [Parted in locale](http://127.0.0.1:4173) e scegli **Usa foto demo** oppure carica i tre scatti.
Servono Node.js compatibile con Vite e un browser con WebGL 2. La demo include tre immagini sintetiche
della stessa persona. La forma del cranio e le aree occluse vengono stimate. La fedeltà geometrica
e la classificazione automatica restano da validare su persone e campioni reali.

## Facial digital twin (moduli di ricerca preesistenti)

**Not a medical device. Not for clinical use. No clinical validation: everything here was exercised only on an analytic
SYNTHETIC head phantom.** See [docs/STATUS.md](docs/STATUS.md) for exactly what exists and what does not.

Upload imaging (DICOM series / NIfTI / NRRD / MetaImage / meshes) -> anatomical layers with provenance and data status
(MEASURED / SEGMENTED / ESTIMATED / MISSING) -> 3D multi-layer viewer -> rigid multimodal registration -> one simulated procedure (genioplasty, finite-element
soft-tissue response, always labelled ESTIMATED) with a material-parameter ensemble map.

## Quick start

```bash
scripts/bootstrap.sh                          # uv venv + pinned deps + editable packages + web build (needs uv, Node 22.12+)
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

Packages: `packages/anatomical-schema`, `services/{ingestion,anatomical-reconstruction,registration,biomechanics,surgical-planning,validation,api}`,
`apps/web`. Contract and storage layout: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tests, demo, validation

```bash
.venv/bin/python -m pytest packages services -q     # all python packages incl. the API
(cd apps/web && npm run typecheck && npm test -- --run && npm run build)
npm install --prefix tests/e2e --no-package-lock   # pinned browser-test dependency
(cd tests/e2e && npx playwright install --with-deps chromium)
node tests/e2e/run.js                               # real browser (Playwright/Chromium) against the real stack
.venv/bin/python scripts/validate_synthetic.py      # writes docs/validation/synthetic_report.{json,md}
node tests/e2e/registration.js                     # protected registration + derived viewer
bash scripts/run_all_tests.sh                       # all test suites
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
* CI builds the Docker image, checks container health and verifies that it serves the web app.

## Registration and access

Upload two sources together and open **Multimodal registration** in the study overview. Choose a fixed
reference and a moving source, then paired landmarks, surface ICP, or intensity registration (CT/MR).
A successful job opens a new registered study; use **Open parent study** to compare with the original.
Transforms and quality metrics are recorded in the manifest. Alignment is always ESTIMATED.

The header's **API access** control accepts the optional server bearer token; the token stays in page memory
and is excluded from session exports. See [docs/REGISTRATION.md](docs/REGISTRATION.md) for coordinates,
landmark JSON, API examples, limits and provenance.

GitHub Actions runs Python/web/browser tests, synthetic validation, a dependency audit and container checks.
All measurements remain synthetic; independent patient-data and clinical validation are still absent.

## Screenshots (synthetic phantom)

![workspace](docs/screenshots/workspace-anatomical.png)
![transparent skin](docs/screenshots/transparent-skin.png)
![skeletal](docs/screenshots/skeletal.png)
![cross section](docs/screenshots/cross-section.png)
![displacement](docs/screenshots/displacement.png)
![uncertainty](docs/screenshots/uncertainty.png)
![before after](docs/screenshots/before-after.png)

Also: `intake.png`, `overview.png`. Synthetic validation: [docs/validation/synthetic_report.md](docs/validation/synthetic_report.md).
