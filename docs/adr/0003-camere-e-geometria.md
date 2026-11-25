# ADR 0003 — Camere prospettiche, fit congiunto della testa e scala metrica (v2)

Stato: Accepted · Data: 2026-11-25

## Contesto

Il percorso originale (`v1`) ricostruiva il volto e i profili in proiezione ortografica implicita (`frontFit` e `profileFit` in `apps/web/src/parted/head.ts`) e proiettava le foto tramite piani affini nello shader:
- non usava gli intrinseci della fotocamera (EXIF o focale equivalente stimata);
- deformava le proporzioni su scatti grandangolari ravvicinati (es. telefono 26 mm eq. a 0,6 m);
- non forniva alcuna scala metrica né una mappa di confidenza per vertice tra aree osservate e aree stimate.

## Alternative considerate

1. **Mantenere la proiezione ortografica.** Scartata: errore di prospettiva crescente su grandangoli e distanza ridotta, assenza di pose prospettiche esatte `P = K [R | t]` necessarie per i Prompt 5–8.
2. **Ottimizzare tutti i `468 × 3 = 1404` offset dei landmark senza riduzione di base.** Scartata: un risolutore Levenberg–Marquardt denso a 1404 incognite non rientra nel budget temporale nel browser (`< 3 s`).
3. **Residuo di sagoma del cranio a due lati su tutto il contorno nei profili.** Durante l'integrazione iniziale è stato diagnosticato su verità sintetica (`docs/briefs/prompt-4-fix.md`) che trattare ogni bordo della maschera come confine dell'ellissoide del cranio produce errori di posa di 18–53° sui profili (soprattutto in pitch): i bordi pelle-sfondo di naso, labbra, mento e collo distano centimetri dal cranio e rendono la posa vera un punto a costo 1,5–3× più alto rispetto a pose ruotate di ±20–30°.

## Decisione

Si adotta il percorso geometrico `v2` (`apps/web/src/parted/geometry/`) come predefinito (`?geometry=v1` resta disponibile come fallback di confronto fino al Prompt 5):

1. **Camere prospettiche e intrinseci.** Ogni foto è modellata da `P = K [R | t]` in convenzione OpenCV (`camera.ts`, proiezione shader `PARTED_PROJECTIVE` condivisa con il bake delle texture in `head.ts`). Gli intrinseci leggono `FocalLengthIn35mmFilm` da EXIF JPEG (`exif.ts`, `status: exif`, incertezza `±3%`) con `f_px = f35 · diag_px / 43,27`; in assenza di EXIF si usa il prior `50 mm ± 40%` raffinato dal fit (`status: fitted`). Punto principale al centro immagine, pixel quadrati, distorsione radiale non modellata nel browser (la calibrazione da tavola ChArUco con eventuale `k1` resta offline in `tools/bench`: `parted-bench calibrate`).
2. **Fit congiunto multi-vista in Web Worker.** In `fitHead.ts` / `pipeline.worker.ts`, Levenberg–Marquardt (`lm.ts`) stima congiuntamente le pose delle 3 viste (inizializzazione frontale via PnP `pnp.ts`, profili da posa nominale centrata su `noseAnchor`), le focali entro `±2σ`, `80` landmark di controllo (campionati per distanza massima, interpolati sui `468` landmark con pesi gaussiani e regolarizzati con laplaciano, ridge e vincolo di gauge rigido) e un ellissoide di cranio. Sui profili senza landmark si usano:
   - `14` ancore mediane naso–mento (`profileAnchors`) con residuo a due lati sulla sagoma;
   - residuo del contorno cranico **a un solo lato** (`Math.min(d, 0)`) su ogni bordo quando il campo di distanza porta i flag pelle/capelli (`SignedDistanceField.skin`), trattando la sagoma osservata come limite superiore e mai come bersaglio attrattivo;
   - prior di rotazione per asse sulle viste senza landmark: `8°` in yaw e `2,5°` in pitch e roll.
3. **Profilo posteriore, sommità e gola dai raggi prospettici.** Poiché il residuo a un solo lato non vincola in modo stretto il cranio posteriore dentro il volume dei capelli, `head.ts` (tramite i helper puri in `silhouette.ts`) retroproietta con i raggi delle camere `v2` stimate il profilo posteriore (`rearAt`), la sommità della fronte (`crownTopRayY`) e la gola (`throat`), applicando un margine capelli (`+0,07` altezza viso dietro, `-0,08` in cima) quando il bordo della maschera è etichettato capelli (`label === 1`) e margine nullo/`-0,025` su pelle, fuso con il modello anatomico.
4. **Scala metrica dall'iride.** Verificato che il `FaceLandmarker` locale fornisce `478` landmark (iridi `468–477`). `irisScale.ts` stima `meters_per_unit` assumendo diametro visibile dell'iride `11,7 ± 0,5 mm`, salvandolo in `scene.json` con stato `estimated` e intervallo al 95%. Sulle scene sintetiche lo scarto di scala (`+16,5–19,2%`) è **informativo e non un gate**, poiché `ground_truth.json` definisce `meters_per_unit = 0,185 m / altezza viso` su una testa le cui proporzioni iride/viso non sono anatomiche (l'estimatore resta validato unitariamente in `irisScale.test.ts`).
5. **Confidenza per vertice.** `confidence.ts` calcola per ogni vertice dei nodi pelle il conteggio di visibilità (`0` = stimato, `1` = osservato in 1 foto, `2` = osservato in `≥ 2` foto) tramite prodotto scalare normale-vista (`> 0,2`), maschera della foto e depth buffer software (risoluzione 256 px). L'attributo `_CONFIDENCE` è scritto in `geometry.glb` e dichiarato in `scene.json` (`nodes[].confidence_attribute`). Orecchie e collo restano marcati stimati dove non osservati.

## Conseguenze e limiti

- **Pitch dei profili stimato:** su una vista di solo profilo il pitch non è osservabile dalla sola sagoma con un cranio ellissoidale; resta ancorato al prior del protocollo di acquisizione (`2,5°`) ed è quindi **stimato**, non misurato.
- **Distorsione radiale assente nel browser:** grandangoli molto spinti con forte distorsione a barilotto possono introdurre residui sistematici ai bordi finché non viene integrato un modello di distorsione.
- **Misura su verità sintetica e demo:** rispetto a `v1`, `v2` riduce nettamente l'errore geometrico su entrambi i rig sintetici (`studio-50mm`: testa allineata Chamfer `1,242` vs `1,923 mm`, HD95 `2,695` vs `5,526 mm`, rotazione max `3,42°` ass. / `2,61°` all., focale max `0,38%`; `phone-26mm`: testa allineata Chamfer `1,868` vs `2,539 mm`, HD95 `4,188` vs `9,455 mm`, rotazione max `3,67°` ass. / `2,01°` all., focale max `0,96%`) senza regressioni su `demo-synthetic` (`face_skin` IoU `0,7498` vs `0,7073`) e mantenendo parità Cycles `0,9997` su tutte le camere. Nessuna capacità è però *validata* finché mancano foto reali secondo `docs/CAPTURE.md` (Prompt 2).
