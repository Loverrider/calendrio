# Prompt 4 — progetto e brief per gli agenti

Stato: progettato il 2026-11-23 dall'orchestratore (Opus), da eseguire con agenti Sonnet.
Ordine: **E** (verità sintetica, Python) e **W1** (moduli geometrici, TS) in parallelo → revisione →
**W2** (integrazione nell'app, stesso agente di W1 via SendMessage) → verifica e gate.

## Diagnosi del codice attuale (apps/web/src/parted)

- `head.ts` `frontFit`: landmark MediaPipe frontali usati in **proiezione ortografica**, correzione del
  rollio, unità = distanza landmark 10 (fronte) – 152 (mento); profondità = z MediaPipe mescolata al
  canonico (`mix(prior, estimated, .66)`).
- `profileFit`: profili ortografici scalati dalla distanza naso–sommità, allineati sul naso.
- Proiezione delle foto nello shader: `photo(map, X, Y, vec3(surface.xy|zy, 1))` = piano affine.
- Cranio (`completeHead`) da ellissoide `scalp` + `rearAt(y)` dai bordi posteriori dei profili.
- Orecchie: sfere deformate a posizione parametrica (`faceWidth`, `earZ`). Collo: anello dal mento.
- Nessuna scala metrica, nessuna intrinseca, nessuna confidenza per vertice.

## Soluzione decisa

1. **Fotocamere prospettiche.** Ogni foto ha una matrice 3×4 `P = K [R | t]` (pixel). Intrinseche:
   EXIF `FocalLengthIn35mmFilm` (f_px = f35 · diag_px / 43.27) → stato `exif`; altrimenti prior
   f35 = 50 mm con incertezza ±40% → stato `prior`; il fit può raffinare f entro il prior → `fitted`.
   Punto principale al centro, pixel quadrati, distorsione ignorata (dichiarato).
2. **Fit congiunto multi-vista** (Levenberg–Marquardt in TS, in worker): incognite = pose delle 3 viste
   (rispetto al frame testa), focale per vista (con prior), forma = offset dei 468 landmark 3D dal
   modello canonico con regolarizzazione laplaciana + parametri del cranio (ellissoide + profilo
   posteriore). Residui: riproiezione prospettica dei landmark frontali; distanza del contorno della
   sagoma proiettata dalla sagoma (trasformata di distanza della maschera) nei profili; landmark dei
   profili solo sul lato visibile e con confidenza alta; prior.
3. **Proiezione delle foto con P** nello shader (uniform mat4 per vista; l'affine attuale è un caso
   particolare). Stessa formula per bake ed export.
4. **Scala metrica stimata** dal diametro dell'iride (landmark 468–477 del modello a 478 punti; se il
   modello caricato ne dà solo 468, STOP e segnalare): 11,7 mm ± 0,5 mm (letteratura) → `meters_per_unit`
   con stato `estimated` e intervallo. La misura vera (ChArUco) resta offline in `tools/bench` per la
   validazione.
5. **Confidenza per vertice**: 2 = visto da ≥2 foto, 1 = da una, 0 = stimato (visibilità = normale
   verso la camera > 0,2, dentro la maschera, non occluso dal resto della testa con test di profondità
   semplice). Orecchie e collo: stato `estimated` salvo dove osservati.
6. **Confronto A/B**: il vecchio percorso resta disponibile con `?geometry=v1` finché il gate non dimostra
   che il nuovo è migliore; poi il nuovo diventa predefinito e v1 si rimuove nel prompt successivo.
7. **Verità sintetica** (closed loop): il motore Cycles renderizza una testa nota da camere prospettiche
   note (focali diverse, anche grandangolo da telefono) → foto sintetiche con EXIF + `ground_truth.json`
   → l'app ricostruisce → `parted-bench geometry` misura errore di forma (Chamfer, HD95 in mm), di posa
   (gradi, % distanza), di focale (%) e di scala (%), sia assoluto sia dopo allineamento di similitudine.

Schema: le aggiunte (`nodes[].confidence_attribute`, campi camera `kind`, `source_photo_role`,
`intrinsics_status`, `focal_px`) sono già in `schema/parted-scene-1.schema.json` (additive, opzionali).

## Gate del Prompt 4

- Sintetico: con il nuovo percorso l'errore di forma (Chamfer medio e HD95 in mm dopo similitudine) e
  l'errore di posa sono **migliori** del percorso v1 su tutte le scene sintetiche; errore di scala
  assoluto riportato (atteso: entro l'incertezza dell'iride).
- Demo e soggetti reali disponibili: IoU della pelle del viso e errore landmark nel report non peggiorano;
  la soglia di rumore si confronta quando ci sono foto reali.
- Gate comune del piano (typecheck, test, build, e2e, engine pytest, report aggiornato, STATUS, ADR 0003).

---

## Brief E — verità sintetica e metriche geometriche (Python)

```
GOAL: a closed-loop synthetic ground truth exists: the local engine renders a known head from known
perspective cameras into a benchmark subject (photos + EXIF + manifest + ground_truth.json), and
parted-bench measures geometry/pose/focal/scale error of any exported Parted scene against it.

CONTEXT: repo D:\AnatomicVisibility (never push, no commits). Read docs/briefs/prompt-4.md (whole file),
schema/README.md, engine/README.md, docs/validation/README.md. engine/ = uv project (bpy 5.3.0,
Python 3.13), tools/bench/ = uv project (Python 3.12). uv: C:\Users\cesar\AppData\Roaming\Python\Python312\Scripts\uv.exe.
A real exported demo scene is at test-results/scene/demo (from `node tests/e2e/export-scene.js`).
Another agent works in apps/ and tests/e2e/ at the same time: do not touch them.

SOLUTION
1. engine: `parted-engine synth <scene> --rig <rig.json> --out <subject_dir> [--spp 128]`.
   rig.json lists cameras: role (front/right/left/three_quarter_left/three_quarter_right/back/top/
   front_reshot), yaw/pitch/distance around the head target, focal35 (mm), image size, optional small
   roll; plus meters_per_unit for the ground truth (default: scale the scene so that the distance between
   the 3D positions of landmark-equivalent points is plausible — simpler: take meters_per_unit = 0.185 /
   face height in scene units, where face height = distance between the head node's top-forehead and chin
   extreme points along y on the front midline; document the choice) and a background colour.
   Renders photo-like images (emission skin texture + hair, neutral background, no transparency), writes
   JPEG quality 95 with EXIF FocalLength and FocalLengthIn35mmFilm (Pillow), the parted-subject/1
   manifest (synthetic true, construction = front/right/left, validation = others, nominal angles,
   sha256) and ground_truth.json: { schema: "parted-ground-truth/1", meters_per_unit, scene sha256,
   cameras: [{ role, K (3×3 px), R, t (scene→camera, OpenCV convention: x right, y down, z forward),
   focal35, width, height }], mesh: "geometry.glb" copied from the scene }.
   Provide two rigs in engine/rigs/: `studio-50mm.json` (all views 50 mm eq, 1.6 m) and
   `phone-26mm.json` (26 mm eq, 0.6 m — strong perspective). Tests: K/R/t round-trip vs a projected
   known 3D point (pixel error < 0.5 px), EXIF written and readable.
2. tools/bench: `parted-bench geometry --gt <subject_dir>/ground_truth.json --scene <exported_scene_dir>
   --out <dir>`: load GT mesh and reconstructed mesh (glTF, use trimesh ONLY if already a dependency —
   otherwise parse glTF minimal with the json chunk + numpy, or pygltflib pinned; justify), sample
   surfaces uniformly (fixed seed), metrics: Chamfer mean and HD95 (scene units and mm using GT
   meters_per_unit) absolute and after best similarity alignment (Umeyama on corresponding... no
   correspondences: use ICP with scale initialised from bounding boxes; document), face-region only
   (points with z above the ear plane) and whole head; camera errors for every scene camera that has
   `source_photo_role` (rotation angle error deg, position error % of distance, focal error %), scale
   error % (scene meters_per_unit vs GT, null if the scene has none). Output JSON + a section merged
   into docs/validation/report.md (synthetic, clearly labelled). Tests on analytic shapes (sphere vs
   scaled/rotated sphere → alignment recovers it; known offset → Chamfer equals offset).
3. tools/bench: `parted-bench calibrate <subject_dir>`: detect the ChArUco board (spec of docs/CAPTURE.md,
   cv2.aruco) in the `charuco` photo, estimate focal length (principal point fixed at centre, k1 optional)
   and write calibration.json (focal_px, reprojection RMS px, status "measured"); test on a synthetic board
   image rendered with a known pinhole (OpenCV warp of the generated board) → focal error < 2%.
4. Run: synth both rigs from test-results/scene/demo into test-results/synth/{studio-50mm,phone-26mm}
   and report image samples checked (MediaPipe face detection succeeds on the synthetic front photo —
   run the bench landmarker on it).

CONSTRAINTS: exact pins, licences compatible with online use, no commits, don't touch apps/ tests/e2e/
schema/. pytest from inside each project dir (not repo root). Never weaken tests; report permission blocks.
VERIFY: engine pytest + ruff green; tools/bench pytest + ruff green; both synthetic subjects pass
`parted-bench validate`; landmarker finds a face on both synthetic fronts.
REPORT: files, rigs, GT conventions, metric definitions, test counts, sample images checked, deviations.
If the plan is wrong, STOP and explain with evidence. Max 3 attempts on the same error.
```

## Brief W1 — moduli geometrici (TS, senza integrazione)

```
GOAL: tested, pure TypeScript modules for perspective cameras, EXIF intrinsics, Levenberg–Marquardt,
PnP, iris scale and vertex confidence exist in apps/web/src/parted/geometry/, ready to be integrated.

CONTEXT: repo D:\AnatomicVisibility (never push, no commits). Read docs/briefs/prompt-4.md (whole file).
React/three 0.170/Vite/vitest. MediaPipe face landmarker in vision.ts (getModels; check whether the
loaded face_landmarker.task returns 478 landmarks incl. iris 468–477 — run it on
apps/web/public/parted/demo-front.webp through a quick Playwright check or reason from the code/model;
if only 468, STOP and report). Canonical face: apps/web/public/parted/canonical-face.obj (used as
`topology.vertices`); verify its units and orientation and document them.
Another agent works in engine/ and tools/ at the same time: do not touch them.

SOLUTION (new folder apps/web/src/parted/geometry/, each module with vitest tests; no app wiring yet):
- exif.ts: minimal JPEG APP1/TIFF parser (both endiannesses) returning Orientation, FocalLength,
  FocalLengthIn35mmFilm, image size if present; never throws on bad data (returns {}). Tests with tiny
  hand-built byte arrays.
- camera.ts: Intrinsics {fx, fy, cx, cy, status: 'exif'|'prior'|'fitted'|'measured', sigmaRel}; from
  EXIF (f_px = f35 · diag_px / 43.27) or prior 50 mm ±40%; Pose {R (3×3), t}; project(), the 3×4 P,
  conversion to/from three.js camera (fov, position, quaternion) and to the bench yaw/pitch convention
  (schema/README.md). Tests: project/unproject round trip, three.js equivalence (project a point with
  both, < 1e-6).
- lm.ts: generic dense Levenberg–Marquardt (residual fn, analytic or forward-difference Jacobian,
  bounds via soft priors, damping schedule, convergence report). Tests: Rosenbrock, a line fit with
  noise, a known rigid transform recovery.
- pnp.ts: pose (+ optional focal) from 2D↔3D correspondences using lm.ts with a robust loss (Huber),
  initialised by an orthographic/weak-perspective solution. Tests: synthetic face points (canonical
  model) projected by a known camera with noise 0.5 px → rotation error < 0.5°, translation < 1%,
  focal < 3% when free.
- irisScale.ts: from front landmarks + intrinsics + pose: iris diameter in scene units (mean of both
  eyes from 468–477 ring points, ellipse-fitted, corrected for distance), meters_per_unit with interval
  from 11.7 ± 0.5 mm and the landmark noise. Tests on synthetic projected circles.
- confidence.ts: per-vertex visibility count for a mesh and a set of cameras (normal·view > 0.2, inside
  a mask callback, coarse depth-buffer occlusion test on a low-res software raster or ray test against
  the mesh BVH-free brute force with a vertex budget — keep it simple and fast enough for ~10k vertices;
  measure time). Tests: a sphere seen from front/right/left → expected counts.
- fitHead.ts (pure, no three scene/DOM): joint fit as described in docs/briefs/prompt-4.md §2, input =
  per-view {landmarks 2D (px), mask distance transform (Float32Array + size), intrinsics}, canonical
  landmarks, initial shape; output = poses, intrinsics (refined), 3D landmarks, skull params, residual
  report (px RMS per view, silhouette RMS). Include distance transform helper (two-pass exact Euclidean
  or Felzenszwalb). Tests: synthetic case — canonical face deformed by a known smooth offset, projected
  into 3 perspective cameras (front, ±90°) with masks rendered by rasterising the projected silhouette of
  a simple head proxy → recovered landmark error < 2% of face width, poses within 1°.
Performance: the whole fit must run in < 3 s in the worker for the demo size; report measured time
(vitest timing or a node benchmark).

CONSTRAINTS: no new dependencies; no changes outside apps/web/src/parted/geometry/ (plus vitest config
only if strictly needed); no commits; never weaken tests; report permission blocks.
VERIFY: `npm --prefix apps/web run typecheck`, `npm --prefix apps/web test -- --run` all green; build OK.
REPORT: modules + public APIs (signatures), landmark count found (468/478), canonical model units,
test results with measured errors and timings, deviations.
If the plan is wrong, STOP and explain with evidence. Max 3 attempts on the same error.
```

## Brief W2 — integrazione (da inviare allo stesso agente di W1 dopo la revisione)

```
Integrate the geometry modules into the app behind the A/B switch (default = new path ONLY if the gate
passes; start with the new path enabled when `?geometry=v2`, old path default, then flip at the end):
- vision.ts: keep EXIF bytes of each photo (exif.ts) and pass image sizes; masks → distance transforms.
- head.ts: build the head from fitHead output (3D landmarks + skull params) in v2; keep v1 untouched.
- Shader photo projection with per-view 3×4 matrices (uniform mat4) for v2; bake (PARTED_BAKE) uses the
  same projection; v1 shader path unchanged.
- meters_per_unit from irisScale (estimated + interval) → scene.json units; cameras of the export gain
  `kind: "photo"`, `source_photo_role`, `intrinsics_status`, `focal_px` for the three construction photos
  (fitted cameras), in addition to the existing view cameras.
- Vertex confidence (confidence.ts) as geometry attribute `_confidence` exported to glTF as `_CONFIDENCE`
  and declared in scene.json `nodes[].confidence_attribute`.
- tests/e2e/export-scene.js and bench-render.js accept `--geometry v1|v2`.
Then run: export v1 and v2 for test-results/synth/studio-50mm and phone-26mm and for the demo; the
orchestrator runs `parted-bench geometry` and the image benchmark. Gates as in docs/briefs/prompt-4.md.
```
