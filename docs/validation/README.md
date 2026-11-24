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

## Verità sintetica: geometria, posa, focale, scala (Prompt 4)

Il motore locale rende una testa nota da camere prospettiche note e l'app la ricostruisce; il benchmark misura l'errore.
Tutti i risultati sono **SINTETICI** (non misure su volti reali).

```powershell
uv run --project engine parted-engine synth test-results/scene/demo --rig engine/rigs/studio-50mm.json --out test-results/synth/studio-50mm
uv run --project engine parted-engine synth test-results/scene/demo --rig engine/rigs/phone-26mm.json --out test-results/synth/phone-26mm
uv run --project tools/bench parted-bench validate test-results/synth/studio-50mm
uv run --project tools/bench parted-bench geometry --gt test-results/synth/studio-50mm/ground_truth.json --scene <scena_esportata> --label v2 --out docs/validation
```

`geometry` scrive `<out>/geometry/<soggetto>.<etichetta>.json` e rigenera `report.md`/`report.json` con la sezione
"Geometria — verità SINTETICA". Definizioni (anche nell'intestazione di `tools/bench/src/parted_bench/geometry.py`):

- Superfici campionate per area (200k punti, seed fisso). **Chamfer** = media delle due distanze medie al campione più
  vicino; **HD95** = massimo dei due 95° percentili; in unità scena e in mm (`meters_per_unit` della verità).
  `sampling_floor` = la stessa superficie campionata due volte (circa 0,4 mm): nessuna ricostruzione può andare sotto.
- *assoluto* = confronto diretto; *allineato* = dopo la similitudine migliore (scala, rotazione, traslazione) trovata con ICP
  simmetrico troncato (trim 0,9; init: rotazione identità, scala = rapporto delle diagonali dei bbox, centri dei bbox).
- *Viso* = nodo `head` con z maggiore del piano delle orecchie (z medio dei nodi `ear_*` della verità), misurato contro la
  superficie `head` dell'altra mesh; *testa intera* = tutti i nodi.
- Camere con `source_photo_role`: errore di rotazione (angolo di R_rec R_gt^T), di posizione (% della distanza
  camera-bersaglio), di focale (%, in pixel normalizzati all'altezza immagine della verità), sia assoluti sia dopo la
  similitudine. Scala: `raw_error_pct` = `meters_per_unit` della scena contro la verità; `physical_error_pct` tiene conto
  dell'unità cambiata dall'allineamento; `null` se la scena non ha `meters_per_unit`.

Calibrazione dalla tavola ChArUco (foto `charuco`): `parted-bench calibrate <soggetto> [--k1]` stima la focale (punto
principale al centro, pixel quadrati) e scrive `calibration.json` (`focal_px`, RMS di riproiezione, inclinazione della
tavola, `status: "measured"`). Con una sola vista planare la **tavola va inclinata** (20-40 gradi): frontale pura non
separa focale e distanza (il comando avvisa sotto i 10 gradi). `k1` da una sola vista è debole, quindi è opzionale.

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
