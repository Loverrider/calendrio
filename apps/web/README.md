# Parted

L’ingresso web carica lo studio di prova del taglio in `src/parted/`.
Esegui `npm ci` e `npm run dev` per lavorare in locale. La build di produzione si serve con `npm run preview`.

Il modello combina i landmark frontali e i contorni di profilo con texture proiettate dalle tre foto.
Il Middle Part usa fibre 3D ancorate alla superficie ricostruita. La tabella 1A–4C e le tre fasce di
spessore determinano la curvatura, la caduta e il diametro delle fibre.
**Originale** mostra il motore precedente dalla stessa inquadratura. **Scarica PNG HD** esporta
l'inquadratura corrente con il motore selezionato. Sulle GPU più capienti l'export raggiunge 2400 × 3000 pixel.
L’analisi della forma è una stima fotografica modificabile. Lo spessore si può scegliere o stimare
da una macro calibrata di un singolo fusto, con esito incerto vicino alle soglie.
Modelli e foto demo in
`public/parted/` sono risorse locali e le foto scelte dall’utente restano nella memoria del browser.
I modelli e la topologia facciale provengono da [MediaPipe](https://github.com/google-ai-edge/mediapipe).
L'implementazione e il protocollo di confronto sono descritti in [docs/parted-hair.md](../../docs/parted-hair.md).

Riferimenti visivi e di classificazione. [Middle Part con taper, Giuseppe Terrasi](https://www.colorami.space/i-tagli-medi-uomo-tendenze-primavera-2026/) · [Tabella dei tipi, L’Oréal Professionnel](https://brandassets.lorealpublications.com/power-of-the-collective/docs/240410_LP_POTC_LESSON_IDENTIFYINGHAIRTYPE_EN.pdf)

## Frontend anatomico preesistente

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
