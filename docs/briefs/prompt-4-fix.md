# Prompt 4 — chiusura: perché v2 è peggio di v1 (diagnosi prima della correzione)

Stato: 2026-11-24. W1 (moduli geometrici) ed E (verità sintetica) sono committati (`f086759`);
W2 (integrazione v2 nell'app) è **implementato ma non committato** e **non passa il gate**.

> **Aggiornamento 24/11 sera.** I numeri della tabella seguente vengono da input **non aggiornati**
> (dump delle 22:36, maschere dei due profili scambiate e ancore del naso errate, precedenti a
> `cleanForGeometry`). Con i dump rigenerati gli errori di posa di A sono 9,9-16,7° (studio) e
> 27-29° (phone): piu' piccoli ma ancora fuori gate. Resta valida la diagnosi, non la loro entita'.

## Prove misurate (test-results/geometry-check, commit f086759, input non aggiornati)

| Soggetto | Ricostruzione | Testa allineato Chamfer / HD95 (mm) | Rotazione max (°) | Posizione max (%) | Scala (%) |
|---|---|---:|---:|---:|---:|
| `studio-50mm` | v1 | **1.92 / 5.53** | n/d | n/d | n/d |
| `studio-50mm` | v2 | 5.83 / 25.4 | 28.2 | 84.0 | +18.9 |
| `phone-26mm` | v1 | **2.54 / 9.46** | n/d | n/d | n/d |
| `phone-26mm` | v2 | 3.41 / 11.2 | 52.6 | 74.1 | +16.4 |

Per camera (v2, assoluto):

| Rig | front rot/pos/focale | left rot/pos/focale | right rot/pos/focale |
|---|---|---|---|
| studio-50mm | 2.3° / 3.9% / −0.03% | 18.5° / 10.0% / −0.8% | 26.2° / 83.1% / −5.5% |
| phone-26mm | 3.5° / 5.2% / −0.9% | 53.1° / 75.9% / −1.2% | 39.7° / 64.6% / +0.09% |

Letture che ne derivano:
- la **vista frontale** (guidata dai landmark) è corretta: posa entro 2–4°, focale entro 1%;
- le **viste di profilo** (nessun landmark: solo campo di distanza della sagoma + `noseAnchor`) sono
  completamente sbagliate, con errori di rotazione **maggiori del prior di 8°** dichiarato in
  `fitHead.ts:402`: quindi o il prior non agisce come previsto, o i residui di sagoma spingono
  l'ottimizzazione fuori dal bacino corretto;
- i test unitari sintetici di `fitHead.test.ts` passano: il fit funziona sugli **input sintetici
  costruiti nel test** e falla sugli **input reali dumpati dall'app** (`test-results/zz-dump/*.json`).
  La differenza sta negli input (maschere del segmentatore, `noseAnchor`, intrinseci, scala del campo)
  o nello stadio `pipeline.ts` / `similarity.ts`, non nel solver generico.

## Decisione sulla scala (nessun codice da cambiare)

L'errore di scala del 16–19% **non è un gate**: il `meters_per_unit` della verità sintetica è definito
come 0,185 m / altezza del viso, mentre la stima dell'app assume un'iride di 11,7 mm; la testa sintetica
non ha proporzioni iride/viso anatomiche, quindi il confronto mescola due ipotesi diverse. La validazione
dell'estimatore dell'iride resta il test unitario su cerchi proiettati noti (`irisScale.test.ts`); il numero
sul soggetto sintetico va riportato come **informativo** nel report e scritto così nell'ADR 0003.

---

## Brief D — diagnosi delle pose dei profili (Sonnet, effort high)

```
GOAL: evidence that answers one question with numbers - are the wrong profile poses of the v2 geometry
an OPTIMISATION failure (the ground-truth poses give a LOWER fit cost than the solution found) or an
OBJECTIVE failure (the ground-truth poses give a HIGHER cost, i.e. masks/intrinsics/conventions are
inconsistent with reality)? No redesign of the fit in this brief.

CONTEXT: repo D:\AnatomicVisibility, branch claude/magical-dirac-cllmu3, uncommitted W2 work in the
working tree (do not commit, do not stash, do not revert). Read docs/briefs/prompt-4-fix.md (whole file)
and docs/briefs/prompt-4.md sections "Soluzione decisa" and "Gate del Prompt 4".
Code: apps/web/src/parted/geometry/{pipeline.ts,fitHead.ts,camera.ts,similarity.ts}.
The v2 fit works in the canonical landmark frame (centimetres); pipeline.ts maps its output onto the
v1 scene frame with one similarity (umeyama(fit.landmarks3D, input.reference)).
Inputs already dumped from the real app (no browser needed): test-results/zz-dump/{studio,phone,demo}.json
(format: see apps/web/src/parted/geometry/zz_debug.test.ts, labels are a base64 Uint8Array).
Ground truth: test-results/synth/{studio-50mm,phone-26mm}/ground_truth.json (cameras K/R/t, OpenCV
convention x right, y down, z forward, in the ENGINE scene frame) and the per-run bench JSONs
test-results/geometry-check/geometry/*.json, whose shape.alignment (rotation, scale, translation)
relates the exported scene frame and the ground-truth frame - determine the direction empirically and
document it (apply it both ways, keep the one that makes the v1 camera positions consistent).
STACK: vitest (apps/web), node 22, Playwright only if you must re-dump. uv for python:
C:\Users\cesar\AppData\Roaming\Python\Python312\Scripts\uv.exe (tools/bench has numpy + Pillow).

SOLUTION (diagnostic harness; keep it inside apps/web/src/parted/geometry/zz_debug.test.ts and
test-results/geometry-diag/ - these files are temporary and will be deleted before the commit):
1. Frame bridge: build, for each of studio and phone, the ground-truth camera poses expressed in the
   FIT frame, by composing (a) the inverse of the pipeline similarity (recompute umeyama(fit.landmarks3D,
   reference) from the dump) with (b) the scene<->ground-truth similarity from the v1 bench JSON.
   Sanity check before anything else: map the GT front camera into the fit frame, project the fitted 3D
   landmarks with it, report the RMS pixel distance from the dumped front landmarks; it must be of the
   order of the front reprojection RMS that the fit itself reports (a few pixels). If it is not, the
   bridge is wrong: fix the bridge first, report the evidence, and do not continue to step 2.
2. Oracle run: call fitHead twice per subject with identical inputs except the pose initialisation:
   (A) as today (nominal yaw + noseAnchor), (B) initialPose = the GT poses from step 1 for all three
   views, with rotationPriorSigmaDeg: 0.5 and silhouetteRotationPriorSigmaDeg: 0.5 so that the solution
   stays at the ground truth. For both, report per view: landmark RMS px, silhouette RMS px (the
   report.views fields), total cost if available, iterations, converged, and the rotation / position
   error of the final poses against GT (degrees, % of camera distance).
   -> If (B) ends with LOWER residuals than (A): optimisation / initialisation problem.
   -> If (B) ends with HIGHER residuals than (A): the objective disagrees with reality. Then localise it:
      report the silhouette residual of every profileAnchors point and of the skull contour points
      separately for (A) and (B), and the same for the front view.
3. Overlays (always, both subjects): for each view write a PNG into test-results/geometry-diag/ showing
   the segmenter foreground mask of the dump with, drawn on top, the projected anchors / skull contour at
   the fitted pose (A) and at the GT pose (B) in two colours, plus the noseAnchor. Dump the projected
   points as JSON from the test and draw them with python/Pillow in tools/bench. These images are the
   proof of whether mask coordinates, sdfScale (fitHead.ts:420, a single scalar for both axes) and the
   pixel frame of the landmarks agree.
4. Report explicitly, with numbers, each of these four checks:
   a. mask grid size vs photo size per view (labelWidth/labelHeight vs width/height) and whether a single
      scalar sdfScale is exact for both axes;
   b. noseAnchor pixel position vs the projection of landmark 1 at the GT pose;
   c. intrinsics used per view (fx, status) vs the GT K (fx from ground_truth.json);
   d. for the profile views, the yaw of the GT pose vs the nominal yaw used for initialisation (sign
      included), expressed in the fit frame.

CONSTRAINTS: no changes to apps/web/src/parted/** other than zz_debug.test.ts, EXCEPT one case: if a check
of step 4 proves an unambiguous coordinate / sign / scale bug (for example a non-square mask grid that
makes sdfScale wrong on one axis, or a yaw sign mismatch), you may fix exactly that bug in the module where
it lives, with a unit test that fails before and passes after, and report it separately. Any change to
priors, weights, residual terms, initialisation strategy or the fit design: STOP and report, do not
improvise. Do not touch engine/, tools/bench/ (read-only, apart from a throwaway script under
test-results/), schema/, docs/. No commits, no push, no new dependencies. Never weaken or delete an
existing test. Report any permission block instead of working around it.
TOOLS/ENV: `npm --prefix apps/web test -- --run <file>` runs one vitest file (the debug test prints to
stdout); `npm --prefix apps/web run typecheck` must stay green; python:
`C:\Users\cesar\AppData\Roaming\Python\Python312\Scripts\uv.exe run --project tools/bench python <script>`.
Keep every command under 10 minutes.
VERIFY: the step 1 sanity check passes (or is reported as the blocker); the (A)/(B) comparison exists for
both subjects with all the numbers listed; the overlay PNGs exist for all 6 views; typecheck green.
REPORT (concise, numbers first): the (A)/(B) table, the verdict optimisation-vs-objective with the figures
that support it, the four checks of step 4, any bug found and fixed with its test, the overlay file paths,
and what you did NOT do. If the plan is wrong, STOP and explain with evidence. Max 3 attempts on the same
error, then report hypotheses and logs.
```

## Dopo la diagnosi (ordine previsto)

1. Correzione decisa dall'orchestratore sulla base delle prove (una causa per volta, con test di regressione).
2. Ri-esecuzione: `node tests/e2e/export-scene.js --subject <synth> --out <dir> --geometry v1|v2` per i
   due rig e per la demo, poi `parted-bench geometry` sui quattro casi.
3. Se v2 batte v1 su tutte le scene sintetiche: v2 diventa predefinito, si rimuovono i file `zz_*`
   di debug, si scrivono ADR 0003, report, STATUS, AVANZAMENTO e si committa.
4. Se v2 non batte v1 dopo la correzione: si riporta all'utente la scelta (restare su v1 e rimandare il
   fit congiunto, oppure investire un altro ciclo), senza dichiarare il Prompt 4 completato.

---

## Diagnosi conclusa (24/11, Brief D): l'obiettivo e' sbagliato, non solo l'ottimizzazione

Esperimento decisivo (sweep del paesaggio di costo: pose dei profili ruotate di un offset noto dalla
verita', rotazione congelata con prior 0,5°, resto libero):

| Soggetto | Asse | −30° | −20° | −10° | **0 (verita')** | +10° | +20° | +30° |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| studio | yaw | 305 | 545 | 597 | **963** | 756 | 582 | 465 |
| studio | pitch | 566 | 369 | 981 | **963** | 989 | 443 | 496 |
| phone | yaw | 488 | 764 | 871 | **1418** | 1060 | 657 | 574 |
| phone | pitch | 626 | 672 | 820 | **1418** | 1534 | 1521 | 858 |

Alla posa vera la costa e' 1,5-3 volte **piu' alta** che a pose sbagliate di 20-30°: la verita' non e' un
minimo. Quindi nessuna inizializzazione o prior puo' salvare il fit: va corretto il residuo.

Localizzazione (residui per termine, alla posa vera):
- `profileAnchors` (14 landmark della mediana, termine a due lati): −7…+6 px, RMS 2,1-3,4 px. **Corretto.**
- contorno del cranio: RMS 27-42 px sui profili. Scomposto: campioni sopra la **pelle del viso** 55-85 px,
  sopra collo/corpo 17-25 px, sopra i **capelli** 27-45 px (negativi, fuori dalla sagoma).
- il termine del contorno non percepisce yaw ne' pitch (costa identica entro il 5% tra A, B e C):
  e' degenere sulla rotazione e, dove il bordo e' pelle, **attira** l'ellissoide sul profilo facciale.

Controlli di coerenza, tutti negativi (nessun bug di convenzione): maschere 960×1280 = foto 960×1280,
`sdfScale` 0,5 esatto sui due assi; `noseAnchor` a 16-19 px dal landmark 1 proiettato alla verita'
(coerente: punta del naso sulla sagoma vs landmark); intrinseci esatti (fx 1848,856 studio / 961,405 phone,
identici alla K della verita'); segno dello yaw corretto (verita' +93,4/−91,9 studio, +96,9/−94,6 phone
contro nominale ±90). L'errore di A e' quasi tutto in **pitch**: −6,5/−12,5° studio, −25,9° phone.

### Causa radice (una frase)

Il termine del contorno del cranio tratta un bordo pelle-sfondo come se il confine dell'ellissoide vi
giacesse, ma in un profilo quel bordo e' il profilo facciale (naso, labbra, mento) e il collo, a
centimetri da qualunque confine del cranio: il residuo a due lati "compra" costa ruotando la testa.

### Correzione decisa (orchestratore, 24/11)

1. Test di regressione prima: caso sintetico con alone di capelli sopra l'ellissoide e profilo facciale
   davanti; la costa alla posa vera deve essere minore che a ±20° di pitch. Deve fallire sul codice attuale.
2. `silhouetteResidual` diventa **a un solo lato per ogni bordo** (`Math.min(d, 0)`): la sagoma e' un
   limite superiore per il cranio, mai un bersaglio. Il termine delle ancore resta a due lati.
3. Prior di rotazione per asse sulle viste senza landmark: yaw 8°, pitch/roll 2,5° (la verita' sta a 2-7°
   di yaw e 0-3° di pitch dal nominale).

Conseguenza da dichiarare nell'ADR 0003: su una vista di solo profilo il **pitch non e' osservabile** dalla
sagoma con un cranio ellissoidale; resta determinato dal prior del protocollo di acquisizione e va marcato
come **stimato**, non misurato.

---

## Esito della chiusura (25/11)

1. La correzione delle pose (`silhouetteResidual` a un solo lato + prior `2,5°` su pitch/roll e `8°` su yaw) ha portato
   le camere di profilo entro `1,3–3,7°` (assoluto) e `< 0,01%` di focale, ma lasciava il cranio fisso su `initialSkull`
   (troppo basso in Y e corto in Z), facendo perdere `v2` su Chamfer testa intera rispetto a `v1`.
2. L'introduzione di `apps/web/src/parted/geometry/silhouette.ts` e l'integrazione in `head.ts` ricostruiscono profilo
   posteriore (`rearAt`), sommità (`crownTopRayY`) e gola (`throat`) mediante raggi prospettici dalle camere `v2`
   (con margine capelli quando il bordo è etichettato `1`), portando `v2` nettamente davanti a `v1` su tutti i criteri.
3. `v2` è stato promosso a percorso predefinito (`mode.ts`, `?geometry=v1` per confronto) e il gate completo è verde
   (risultati ufficiali in `docs/validation/report.md`, decisione in `docs/adr/0003-camere-e-geometria.md`):

| Soggetto | Ricostruzione | Testa assoluto Chamfer / HD95 (mm) | Testa allineato Chamfer / HD95 (mm) | Viso allineato Chamfer / HD95 (mm) | Rotazione max (°) ass. / all. | Posizione max (%) | Focale max (%) |
|---|---|---:|---:|---:|---:|---:|---:|
| `studio-50mm` | v1 | 4.239 / 13.51 | 1.923 / 5.526 | 1.931 / 5.165 | n/d | n/d | n/d |
| `studio-50mm` | **v2** | **1.718 / 3.325** | **1.242 / 2.695** | **1.336 / 2.843** | 3.422 / 2.611 | 5.67 | 0.3785 |
| `phone-26mm` | v1 | 3.691 / 9.217 | 2.539 / 9.455 | 2.328 / 7.248 | n/d | n/d | n/d |
| `phone-26mm` | **v2** | **1.979 / 4.207** | **1.868 / 4.188** | **1.698 / 3.405** | 3.665 / 2.008 | 3.474 | 0.9635 |
