# Validazione: come riprodurre le misure

Questa cartella contiene i risultati del benchmark di accuratezza di Parted (strumento in `tools/bench`):

- `subjects/<subject_id>.<engine>.json`: tutti i numeri per soggetto e motore (trasformazioni di allineamento, metriche per
  vista e regione, sha256 dei modelli, versioni dei pacchetti, commit git). Nessuna immagine, nessun timestamp.
- `report.md` e `report.json`: aggregati di **tutti** i file in `subjects/` (media, mediana, p95, caso peggiore, n; rapporto
  con la soglia di rumore). Righe SINTETICHE evidenziate. L'unico timestamp è nell'intestazione di `report.md`.

I dati reali non sono mai nel repository (`PARTED_DATA_DIR`, vedi `docs/CAPTURE.md`); qui finiscono solo numeri.
Il demo (`tools/bench/subjects/demo-synthetic`) è **sintetico** e non ha viste di validazione: le sue righe sono
adattamento sulle foto di costruzione, non una validazione.

## Requisiti

- Windows con Python 3.12 (`py -3.12`; non usare 3.15) e `uv` (`py -3.12 -m pip install --user uv==0.13.9`; l'eseguibile
  finisce in `%APPDATA%\Python\Python312\Scripts`).
- Node per lo script dei render (`tests/e2e`, Playwright + Chrome) e il build del web app servito in locale.
- Il benchmark gira su **CPU** in modo deterministico (seed fissi, `torch.use_deterministic_algorithms(True)`, un thread).

```powershell
uv sync --project tools/bench          # crea tools/bench/.venv con le versioni esatte di uv.lock
```

## Pesi dei modelli

- Segmentazione e landmark: `apps/web/public/parted/segmenter.tflite` (MediaPipe selfie multiclasse 256x256) e
  `apps/web/public/parted/face_landmarker.task`: gli stessi file dell'app, nessun altro download.
- LPIPS: i pesi lineari `alex.pth` sono inclusi nel pacchetto `lpips` (BSD-2); i pesi AlexNet (ImageNet) sono **scaricati da
  torchvision al primo uso** in `%USERPROFILE%\.cache\torch\hub\checkpoints\alexnet-owt-7be5be79.pth` (233 MB) e usati offline
  dopo. Gli sha256 di tutti i modelli sono registrati in ogni JSON (`provenance.models_sha256`).

## Procedura

1. Servire l'app (build di produzione) e rendere le pose del soggetto con lo script Playwright. Lo script legge il
   manifest, rende alle pose di tutte le foto di costruzione e validazione e scrive
   `<renders>/<engine>/<role>.png`, `<renders>/<engine>/poses.json` e `<renders>/run.json`:

   ```powershell
   node tests/e2e/bench-render.js --subject tools/bench/subjects/demo-synthetic --out D:\PartedData\renders\demo --engine both
   ```

   (opzioni e variabili d'ambiente nell'intestazione di `tests/e2e/bench-render.js`).

2. Validare il soggetto e lanciare il benchmark per ciascun motore (`fibres`, `legacy`). Ogni esecuzione aggiorna il
   report aggregando tutti i soggetti già presenti in `docs/validation/subjects`:

   ```powershell
   uv run --project tools/bench parted-bench validate tools/bench/subjects/demo-synthetic
   uv run --project tools/bench parted-bench run --subject tools/bench/subjects/demo-synthetic --renders D:\PartedData\renders\demo --engine fibres --out docs/validation
   uv run --project tools/bench parted-bench run --subject tools/bench/subjects/demo-synthetic --renders D:\PartedData\renders\demo --engine legacy --out docs/validation
   ```

   Per un soggetto reale: `--subject "$env:PARTED_DATA_DIR\subjects\<id>"`. Per rigenerare solo il report:
   `parted-bench report --out docs/validation`.

3. Verificare la riproducibilità: rieseguire e confrontare gli sha256 di `docs/validation/subjects/*.json` (devono essere
   identici a parità di input, commit e versioni).

## Stato dei capelli nei render

Parted oggi rende sempre il taglio di destinazione (Middle Part), non i capelli attuali del soggetto
(`hair_state: "middle_part_cut"` in `run.json` e in `poses.json`; se manca il campo vale `middle_part_cut`). Finché il render
non mostra i capelli attuali (`current`), le metriche di **capelli**, **attaccatura** e **sagoma testa** (capelli + pelle)
sono calcolate ma marcate `comparable: false`, escluse da medie e rapporti e riportate nella sezione "NON CONFRONTABILI"
di `report.md`. Restano confrontabili la **pelle del viso** (compresi IoU e F-score di bordo) e i **landmark**.

## Test dello strumento

```powershell
cd tools/bench
uv run pytest -q
uv run ruff check .
cd ../..
```

Lanciare pytest dalla cartella `tools/bench`: dalla radice del repository raccoglierebbe anche `test-results/`.

## Sicurezza dei dati

- Il tool rifiuta di scrivere immagini di soggetti reali dentro il repository (`--debug-dir` dentro il repo con soggetto non
  sintetico → errore). I JSON contengono solo numeri, id pseudonimi e sha256.
- Nessun upload: tutto è locale. L'unico accesso di rete è il download una tantum dei pesi AlexNet da torchvision.
