# Status (honest)

**Research prototype. Not a medical device. Not for clinical use. Zero clinical validation: no real patient data was
available or used; every number in this repository comes from an analytic SYNTHETIC phantom.**

Status values: `implemented + tested on synthetic data` | `partial` | `not implemented`.

NOTE on the "15 sections of the product directive": the directive text was not available in the repository when this
table was written. The 15 rows below are the capability areas inferred from the architecture contract and the milestone
list; map them to the directive's own numbering before relying on the section numbers.

## Capability areas

| # | Area | Status | What exists | What is missing |
|---|---|---|---|---|
| 1 | Data import (DICOM, NIfTI, NRRD, MetaImage, meshes, DICOM-SEG, archives, sidecar JSON) | implemented + tested on synthetic data | `fdt_ingestion`: sniffing, DICOM series grouping, PHI filtering, QC issues, archive expansion, never-crash on bad files; API upload streams to disk, sha256, read-only originals | Tested only on synthetic/generated files; no vendor-specific DICOM quirks, no PACS/DICOMweb, no compressed transfer syntaxes beyond what pydicom/SimpleITK handle |
| 2 | Multi-layer anatomical data model with provenance and data status | implemented + tested on synthetic data | `fdt_schema` (MEASURED/SEGMENTED/ESTIMATED/MISSING, provenance chain to source sha256, QC), MISSING layers never invented | Only skin, one unseparated bone layer (CT), skin only (MR), or whatever a label file declares; no cartilage/muscle/nerve/vessel/fat/ligament layers |
| 3 | Reconstruction / segmentation from imaging | partial | Threshold segmentation (CT HU, CBCT multi-Otsu), Otsu for MR skin, marching cubes meshes, label-file layers | No ML segmentation; skull/mandible not separated; MR bone not segmented; no teeth; CBCT thresholds uncalibrated |
| 4 | Multimodal registration | implemented + tested on synthetic data (rigid) | `fdt_registration`: paired-landmark rigid fit, trimmed surface ICP, SimpleITK mutual information; protected API job and overview UI; new derived study, unchanged originals, transform/provenance chain, FRE and separate validation TRE | No independent patient validation, non-rigid alignment, automatic landmarks, global pose estimation or 3D landmark-picking UI; metrics do not establish anatomical accuracy |
| 5 | AI segmentation and manual correction | not implemented | Nothing | MONAI/PyTorch models, training, correction UI |
| 6 | Biomechanical simulation (FEM) | partial | `fdt_biomechanics`: tet mesh from labels (staircase), linear / neo-Hookean / Mooney-Rivlin, Newton + load stepping, quality checks; domain-cropped solves | No contact/collision, viscoelastic, poroelastic, Ogden, mixed u-p (P1 locking above nu 0.45), muscle activation, sliding, anisotropy; staircase geometry; direct solver limits size |
| 7 | Surgical planning | partial | Genioplasty only: heuristic default plan, rigid chin segment, bonded soft tissue, plan guards | Every other procedure (orthognathic, rhinoplasty, ... are registered as not implemented); osteotomy not re-meshed; no bone step/gap modelling; no cephalometry |
| 8 | Prediction with uncertainty | partial | Monte-Carlo material ensemble (E, nu) -> per-vertex std map | Only Poisson ratio affects displacement in this model; geometry/boundary/biology uncertainty NOT included, so the map underestimates uncertainty; no time evolution (healing, oedema), no calibrated intervals |
| 9 | 3D web visualisation | implemented + tested on synthetic data | React/three.js: layers, opacity, transparent skin, cross-section, displacement/uncertainty colouring, before/after, measurement, plane picking, PNG/session export; real-browser e2e | Cross-section has no stencil cap; no DICOM slice viewer/MPR; no VR; not tested on real meshes or other browsers/GPUs |
| 10 | Cinematic / photoreal rendering | not implemented | UI mode is disabled and says so | Unreal/RTX/path tracing, SSS skin, hair, EXR/8K export, server rendering |
| 11 | Validation | partial | `fdt_validation` metrics; synthetic phantom report (`docs/validation`) | Validation on independent real datasets (none available); no clinical outcome comparison; no inter-observer data |
| 12 | Backend API, jobs, storage | partial | FastAPI service per contract, job runner with persisted records, cancellation, restart recovery, filesystem storage | Single-process thread pool (not a distributed queue), no database, no object storage, no horizontal scaling, no resumable jobs |
| 13 | Security and privacy | partial | Optional shared bearer token supported by the web UI (memory only), CORS dev origin only, security headers, audit log, PHI filtering of DICOM metadata, filesystem deletion, upload caps, path-traversal-safe ids/filenames | No encryption at rest, no user accounts / authorisation / tenant isolation, no TLS termination, no secure erase, no PHI de-identification of pixel data, no penetration test |
| 14 | GPU / performance / reliability | not implemented (GPU) / partial (reliability) | Pre-solve dof guard, domain cropping, registration optimization deadline; honest job states | No GPU computing, no iterative/GPU solvers for large models, no hard timeout for FEM solves, no load testing, no monitoring |
| 15 | Regulatory and clinical safety | not implemented | Disclaimers in UI/API (ESTIMATED, not validated), fail-loud simulation | No regulatory compliance of any kind (MDR/FDA, ISO 13485/14971/62304), no risk file, no clinical evaluation |

## Milestones

| # | Milestone | Status | What exists | What is missing |
|---|---|---|---|---|
| 1 | Infra + data model + import | implemented + tested on synthetic data | Monorepo, schema, ingestion, API, storage, scripts, Dockerfile/compose (image build, health and static web serving checked in CI) | Database/object storage, real-data import testing |
| 2 | Multi-layer 3D viewer | implemented + tested on synthetic data | See area 9; screenshots in `docs/screenshots/` | Real-data performance (large meshes), MPR |
| 3 | Multimodal registration | implemented + tested on synthetic data (rigid) | Landmark / surface ICP / intensity alignment; protected cancellable jobs; derived-study viewer; transform and error reports | Independent real-data accuracy, non-rigid registration, automatic landmarks, 3D landmark-picking UI |
| 4 | AI segmentation + assisted correction | not implemented | Threshold segmentation only (area 3) | ML models, correction UI |
| 5 | FEM of one procedure | partial | Genioplasty (see areas 6-7), cropped domain, dof guard | Clinical fidelity (bonded tissue, homogeneous soft tissue, immediate response only) |
| 6 | Cinematic server rendering | not implemented | - | Entire milestone |
| 7 | Prediction + uncertainty | partial | Material ensemble map | Honest uncertainty quantification, healing/oedema |
| 8 | Validation on independent datasets | not implemented | Synthetic phantom report only | Any real/independent dataset |
| 9 | GPU / reliability / security | not implemented (GPU) / partial | See areas 13-14 | GPU, encryption at rest, authN/Z, hardening, ops |
| 10 | Full web integration | implemented + tested on synthetic data | Browser e2e against the real API: upload -> reconstruct -> view -> simulate -> uncertainty -> before/after -> export; protected registration -> derived viewer -> parent | Cross-browser matrix, accessibility audit, multi-user authentication |

## Known limitations that affect interpretation

* The synthetic phantom is separable by construction; segmentation Dice 1.0 on it means nothing about real scans.
* With prescribed bone motion and one homogeneous soft material, Young's modulus cancels out of the displacement.
* The computational domain is truncated around the osteotomy (default sphere radius `roi + 60 mm`); displacement is forced to
  zero at the artificial boundary and skin vertices beyond it are reported as zero.
* CI checks the Docker build, compose configuration, container health and static serving; no container load test or clinical validation has been performed.


## Continuation: registration and reproducible checks

The rigid-registration milestone now has a package, regression tests, protected asynchronous API jobs
and a web workflow. Results are separate studies with independent copies of their originals, new layer ids,
transformed label-grid geometry and traceable registration records. Parent simulations stay on the parent.
See [REGISTRATION.md](REGISTRATION.md) for method assumptions, input format and remaining limits.

The optional bearer token now works throughout the bundled web client, including progress-reporting
multipart uploads and meshes. It is stored only in page memory and is excluded from session exports.

GitHub Actions checks Python tests, web typecheck/unit tests/build, the existing synthetic browser workflow,
a protected registration browser workflow, synthetic validation, npm audit, Docker build and container health.
The dependency lockfile is committed; checks use it without updating dependencies.

This continuation completes a testable rigid-registration workflow. It does not complete the missing
AI segmentation, cinematic rendering, clinical validation, GPU/distributed processing or regulatory milestones.
Those capability gaps remain listed above.
