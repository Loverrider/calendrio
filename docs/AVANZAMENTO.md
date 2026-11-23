# Avanzamento del piano in 10 prompt

Piano: [PIANO-10-PROMPT.md](PIANO-10-PROMPT.md).

| # | Prompt | Stato |
| ---: | --- | --- |
| 1 | Pulizia: solo Parted, baseline congelata | completato |
| 2 | Definire e misurare l'accuratezza (protocollo, dati, benchmark) | da fare |
| 3 | Formato scena condiviso e motore di riferimento locale | da fare |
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
