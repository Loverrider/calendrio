# Facial Digital Twin — web frontend

React 18 + TypeScript (strict) + plain three.js (Vite). No mock data in the app: everything is read from the
HTTP API defined in `docs/ARCHITECTURE.md` (section 5).

## Run

```bash
npm install
npm run dev          # http://localhost:5173, proxies /api -> http://127.0.0.1:8000
npm run typecheck    # tsc --noEmit (strict)
npm test -- --run    # vitest + jsdom
npm run build        # typecheck + production bundle in dist/
npm run preview
```

Environment: `VITE_API_BASE` (default `/api/v1`) is the API base URL. Set it to an absolute URL
(e.g. `http://localhost:8000/api/v1`) to bypass the dev proxy; the backend must then allow CORS for the origin.

## Layout

- `src/api/` typed client (`types.ts` mirrors contract sections 3 and 5), `pollJob` with backoff, typed `ApiError`
- `src/core/` pure logic: LPS->three matrix, colormaps, view-mode resolution, session export/import
- `src/store/` zustand store, actions, simulation runner
- `src/viewer/` three.js engine (`ViewerEngine`), mesh registry, scalar-colour helpers
- `src/components/` intake, study overview, workspace (layers, procedure, toolbar, viewport)

## Real vs. not implemented

Real (wired to the API): upload + ingestion job polling, study list/open/delete, source/layer/QC inventory,
layer meshes, genioplasty defaults, simulation submit/poll/result, deformed meshes, displacement/uncertainty
colouring, before/after, cross-section clipping, measurement, bone plane picking, PNG and session export/import.

Not implemented (UI says so): Photorealistic mode (needs a server-side cinematic pipeline), orthognathic,
mandibular/maxillary osteotomy, rhinoplasty and soft-tissue procedures. Cross-section uses a clipping plane with
double-sided rendering (no stencil cap). Simulation output is always shown as ESTIMATED — not clinically validated.

Units are millimetres everywhere. The LPS->three mapping (x=L, y=S, z=-P) is applied once on the root group.
