# Avanzamento del piano in 10 prompt

Piano: [PIANO-10-PROMPT.md](PIANO-10-PROMPT.md).

| # | Prompt | Stato |
| ---: | --- | --- |
| 1 | Pulizia: solo Parted, baseline congelata | completato |
| 2 | Definire e misurare l'accuratezza (protocollo, dati, benchmark) | in corso: strumenti pronti, mancano le foto reali |
| 3 | Formato scena condiviso e motore di riferimento locale | completato |
| 4 | Camere e geometria della testa accurate | completato |
| 5 | Pelle, luce e colore fedeli | da fare |
| 6 | Analisi dei capelli dalle foto | da fare |
| 7 | Groom: capelli attuali e taglio Middle Part fisicamente coerente | da fare |
| 8 | Render fotorealistico locale e "foto dopo" | da fare |
| 9 | Conversione per il web | da fare |
| 10 | Pubblicazione online | da fare |

## Note

- Data: 2026-11-23.
- Prompt 1: il Facial Digital Twin è archiviato nel tag locale `archive/fdt-final`, commit `98a6668afb7cbcf4bd149dda69282bb0be54079a`.
- Prompt 1 completato: 238 file del Facial Digital Twin rimossi; typecheck, 8/8 test unitari, build ed e2e
  Playwright verdi (RTX 3060). Baseline dei render in `docs/baseline/`. Il job CI con
  `PARTED_SOFTWARE=1` e Chromium non è ancora stato eseguito su GitHub.
- Prompt 2 (parte strumenti): protocollo `docs/CAPTURE.md`, manifest `parted-subject/1`, hook `?bench=1` +
  `tests/e2e/bench-render.js`, benchmark Python `tools/bench` (63 test, deterministico), baseline del demo
  SINTETICO in `docs/validation/report.md` (solo viste di costruzione). Le metriche dei capelli sono
  "non confrontabili" finché l'app mostra solo il taglio (fino al Prompt 7).
  Prossimo passo: foto reali di almeno 1 soggetto secondo `docs/CAPTURE.md`, poi validazione e chiusura del Prompt 2.
- Prompt 3 (in corso, non committato al momento della nota):
  - fatto: contratto `schema/parted-scene-1.schema.json` + `schema/README.md`; export web (`sceneExport.ts`,
    hook `exportScene`, `tests/e2e/export-scene.js`, render web con alpha esatta), verificato: 24 test, e2e OK,
    scena demo valida in `test-results/scene/demo`;
  - in lavorazione: motore `engine/` (Blender Cycles via bpy), test camera/furnace, comando `parity`, ADR 0001-0002;
  - da sapere: le curve del groom sono punti di controllo Catmull-Rom (15 per fibra) da tessellare come la GPU;
    nella texture della testa restano 2 triangoli al polo con colori errati (zona coperta dai capelli).
- Prompt 3 completato: motore `engine/` (bpy 5.3.0 / Blender Cycles, Python 3.13, OptiX su RTX 3060),
  79 test (camera vs cerchio analitico IoU ≥ 0,998; furnace pelle 0,9996, capelli 1,0000; determinismo CPU),
  ADR 0001-0002. Parità sagome web vs Cycles sulla demo: testa IoU 0,9997-0,9998 (gate 0,99), con capelli
  0,990-0,995. Render 256 spp: 6-9 s per camera su GPU. Prossimo: Prompt 4 (camere e geometria).
- Prompt 4: progettato (in attesa del reset del limite). Progetto e brief pronti in `docs/briefs/prompt-4.md`;
  schema esteso con campi opzionali (confidenza per vertice, camere delle foto). Da lanciare: brief E e W1
  in parallelo, poi W2.
- Prompt 4 (24/11/2026, in corso, NON completato): W1 (moduli geometrici) ed E (verità sintetica +
  `parted-bench geometry` + `parted-engine synth`) committati in `f086759`; W2 (integrazione v2) è nel
  working tree, non committato, e **non passa il gate**: sulla verità sintetica v2 è PEGGIORE di v1
  (studio-50mm: Chamfer allineato 5,83 mm vs 1,92 mm; phone-26mm: 3,41 mm vs 2,54 mm) con errori di posa
  delle camere di profilo di 18-53° e 10-84% della distanza, mentre la camera frontale è corretta
  (2-4°, focale entro 1%). Diagnosi e brief in `docs/briefs/prompt-4-fix.md`; l'errore di scala dell'iride
  (16-19%) non è un gate (la testa sintetica non ha proporzioni iride/viso anatomiche).
- Prompt 4 completato (25/11/2026):
  - chiusura tecnica: `silhouetteResidual` a un solo lato con flag `skin` + prior per asse (`yaw` 8°, `pitch`/`roll` 2,5°)
    risolve le pose dei profili (`<= 3,67°` ass. / `<= 2,61°` all., focale `< 1%`); aggiunta la retroproiezione
    prospettica (`silhouette.ts` + `head.ts`) per profilo posteriore, sommità e gola con margine capelli quando il
    bordo è etichettato capelli (`label === 1`); rimossi i file temporanei di debug (`zz_*`, `TMPDEBUG`); `v2` promosso
    a predefinito (`mode.ts`, `?geometry=v1` per confronto).
  - verità sintetica (`parted-bench geometry`, determinismo verificato SHA-256):
    - `studio-50mm`: v2 testa allineata Chamfer `1,242 mm` / HD95 `2,695 mm` (vs v1 `1,923 / 5,526`), assoluto `1,718 / 3,325`
      (vs v1 `4,239 / 13,51`), viso allineato `1,336 / 2,843` (vs v1 `1,931 / 5,165`); rotazione max `3,422°` ass. / `2,611°` all.,
      posizione max `5,67%`, focale max `0,3785%`, scala raw/fisica `18,68% / 19,24%` (informativa).
    - `phone-26mm`: v2 testa allineata Chamfer `1,868 mm` / HD95 `4,188 mm` (vs v1 `2,539 / 9,455`), assoluto `1,979 / 4,207`
      (vs v1 `3,691 / 9,217`), viso allineato `1,698 / 3,405` (vs v1 `2,328 / 7,248`); rotazione max `3,665°` ass. / `2,008°` all.,
      posizione max `3,474%`, focale max `0,9635%`, scala raw/fisica `16,48% / 17,51%` (informativa).
  - `demo-synthetic` (non regressione): `fibres` `face_skin` IoU `0,7498` (vs `0,7073` v1), `landmark_err_px` `2,479` (`_stable` `1,074` vs `1,365`);
    `legacy` `face_skin` IoU `0,7099` (vs `0,5482`), `landmark_err_px` `2,655` (vs `2,926`). Nessun soggetto reale disponibile (manca Prompt 2).
  - parità Cycles su `demo-v2`: IoU solo testa `0,9997` su `front`, `right`, `left`, `back` (gate `>= 0,99` SUPERATO).
  - suite e ADR: `typecheck` 0 errori, `vitest` 15 file / 91 test verdi, `build` OK, `parted.js` e2e verde, `engine/` `96 passed` + `ruff` OK,
    `tools/bench/` `85 passed` + `ruff` OK, scritto ADR 0003. Prossimo passo: Prompt 5 (pelle, luce e colore fedeli) o foto reali del Prompt 2.
