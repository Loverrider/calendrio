# Passaggio di consegne · Parted

Aggiornato al 2026-11-25. Questo file basta a un'altra IA (o persona) per capire il progetto e finirlo.

## 1. Che cos'è

**Parted** è un'app web (React + Vite + Three.js/WebGL 2, in `apps/web`) che:
- ricostruisce una **testa 3D** da tre foto (frontale, profilo sinistro, profilo destro) con MediaPipe nel browser;
- analizza i capelli (tipo 1A–4C da una foto di una ciocca, colore, spessore);
- genera i **capelli a fibre 3D** e mostra il taglio **Middle Part con taper** a 360°, con esportazione PNG HD;
- elabora tutto **sul dispositivo**: nessuna foto lascia il browser.

**Obiettivo dell'utente:** immagini il più possibile identiche alla realtà, con un motore di rendering
locale, poi pubblicazione online come sito.

**Architettura ibrida (decisa, ADR 0001):**
- `engine/` — motore di riferimento **locale** in Python: Blender Cycles via `bpy` 5.3.0 (path tracing,
  OptiX su RTX 3060), Python 3.13 con uv. È la "verità" visiva e serve a calibrare il web.
- `apps/web` — motore real-time nel browser, da calibrare sul motore locale (test di parità).
- `schema/parted-scene-1.schema.json` — formato di scena condiviso tra web e motore (ADR 0002).
- `tools/bench` — benchmark Python dell'accuratezza contro foto reali.

**Definizione di accuratezza:** "100%" non è letterale. La metrica guida è
`errore del render / soglia di rumore`, misurato su **viste di validazione** non usate per costruire il
modello. La soglia di rumore è la differenza tra due foto reali scattate a pochi secondi.
Dettagli: `docs/PIANO-10-PROMPT.md`, sezione 0.

Il vecchio prototipo "Facial Digital Twin" è stato rimosso; è archiviato nel tag git `archive/fdt-final`.

## 2. Regole da rispettare

- Mai dichiarare accuratezze non misurate; riportare media, mediana, p95, caso peggiore.
- Zone non osservate marcate come **stimate**; nessuna alterazione silenziosa; niente IA generativa che
  inventa pixel nel risultato.
- Foto reali = dati biometrici: mai nel repository, solo in `PARTED_DATA_DIR`, con consenso.
- Licenze compatibili con la pubblicazione online (no FLAME, FaceScape, insightface senza ok dell'utente).
- Dipendenze a versione esatta. Non indebolire i test per farli passare.
- Un prompt è chiuso solo quando il suo **gate** è verde. Commit sul branch, push solo se richiesto.
- Rispondere all'utente in italiano.

## 3. Stato attuale

Lo stato aggiornato è sempre in `docs/AVANZAMENTO.md`. In sintesi:

| # | Prompt | Stato |
| ---: | --- | --- |
| 1 | Pulizia, solo Parted, baseline | completato (`001a91e`) |
| 2 | Accuratezza: protocollo, dati, benchmark | strumenti pronti; **mancano le foto reali** dell'utente |
| 3 | Formato scena e motore locale | completato (`baa7e20`, `2073581`) |
| 4 | Camere e geometria della testa | completato (`ADR 0003`, `v2` predefinito) |
| 5–10 | Pelle e luce, analisi capelli, groom, render finale, web, pubblicazione | da fare |

**Prompt 4 completato.** Il percorso geometrico `v2` (`apps/web/src/parted/geometry/`) è predefinito
(`?geometry=v1` resta come fallback di confronto fino al Prompt 5): camere prospettiche `P = K [R | t]`
con intrinseci da EXIF o prior `50 mm ± 40%`, fit congiunto LM in Web Worker, residuo sagoma cranio
a un solo lato, retroproiezione prospettica di profilo posteriore/sommità/gola (`silhouette.ts`),
scala metrica da iride (`estimated`) e confidenza per vertice `_CONFIDENCE` esportata in glTF.
Dettagli e limiti: `docs/adr/0003-camere-e-geometria.md` e `docs/validation/report.md`.

## 4. Comandi

```powershell
npm --prefix apps/web ci
npm --prefix apps/web run typecheck
npm --prefix apps/web test -- --run
npm --prefix apps/web run build
npm --prefix apps/web run preview -- --host 127.0.0.1 --port 4173 --strictPort
node tests/e2e/parted.js
```
Motore e benchmark: vedi i README in `engine/` e `tools/bench` (si usano con `uv run`).

## 5. File da leggere, in ordine

1. `docs/HANDOFF.md` (questo file)
2. `docs/AVANZAMENTO.md` — stato e note di ogni prompt
3. `docs/PIANO-10-PROMPT.md` — principi comuni, gate comune e **testo dei 10 prompt**
4. `docs/adr/` (incluso `0003-camere-e-geometria.md`)
5. `docs/STATUS.md`, `docs/CAPTURE.md`, `docs/parted-hair.md`, `schema/README.md`

## 6. Prompt di avvio per l'altra IA

Incolla questo come primo messaggio:

```
Esegui il Prompt 5 di docs/PIANO-10-PROMPT.md (Pelle, luce e colore fedeli).
Prima leggi docs/HANDOFF.md, docs/AVANZAMENTO.md, docs/PIANO-10-PROMPT.md (sezione 0 e Prompt 5)
e docs/adr/0001-motore-ibrido.md, 0002-formato-scena.md, 0003-camere-e-geometria.md.
Verifica prima lo stato con git status e i comandi di build/test. Rispetta le regole della sezione 2
di docs/HANDOFF.md. Chiudi con il gate comune e aggiorna docs/STATUS.md e docs/AVANZAMENTO.md.
```

Per i prompt successivi (6–10) incolla, uno alla volta:

```
Esegui il Prompt N di docs/PIANO-10-PROMPT.md. Prima leggi docs/HANDOFF.md e docs/AVANZAMENTO.md.
Chiudi con il gate comune e aggiorna docs/AVANZAMENTO.md.
```

Cosa servirà dall'utente: foto reali secondo `docs/CAPTURE.md` (Prompt 2, almeno 1 soggetto, 5 per
"validato"); etichette dei tipi di capello (Prompt 6); eventuali prima/dopo reali e valutatori per il
test cieco (Prompt 7–8); scelta di hosting, account e dominio (Prompt 10).
