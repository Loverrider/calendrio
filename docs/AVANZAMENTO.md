# Avanzamento del piano in 10 prompt

Piano: [PIANO-10-PROMPT.md](PIANO-10-PROMPT.md).

| # | Prompt | Stato |
| ---: | --- | --- |
| 1 | Pulizia: solo Parted, baseline congelata | completato |
| 2 | Definire e misurare l'accuratezza (protocollo, dati, benchmark) | in corso: strumenti pronti, mancano le foto reali |
| 3 | Formato scena condiviso e motore di riferimento locale | completato |
| 4 | Camere e geometria della testa accurate | da fare |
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
