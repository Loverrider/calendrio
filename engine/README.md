# parted-engine

Motore di riferimento locale di Parted: valida e path-traccia scene `parted-scene/1`
(contratto in `../schema/README.md`) con Blender Cycles tramite il modulo `bpy`. Decisioni:
`../docs/adr/0001-motore-ibrido.md`, `../docs/adr/0002-formato-scena.md`.

## Installazione

Serve [uv](https://docs.astral.sh/uv/). `bpy` 5.3.0 richiede Python 3.13 (uv lo installa).

```
uv python install 3.13
uv sync --project engine          # scarica bpy (~350 MB), numpy, jsonschema, pillow + pytest, ruff
```

Versioni esatte in `pyproject.toml` / `uv.lock`. Licenza: `bpy` è GPL-3.0; il motore è uno strumento
locale non distribuito con il sito.

## Comandi

```
uv run --project engine parted-engine validate <scena>
uv run --project engine parted-engine render <scena> --camera <nome|all> --spp 128 --seed 0 \
    --device auto|gpu|cpu [--no-hair] [--denoise] --out <cartella>
uv run --project engine parted-engine parity <scena> --out <cartella> [--spp 16]
uv run --project engine parted-engine synth <scena> --rig engine/rigs/studio-50mm.json --out <soggetto> [--spp 128]
```

- `validate`: schema JSON, sha256 e dimensione di ogni file, percorsi sicuri, conteggi di
  `groom.bin`. Exit 0/1.
- `render`: per camera scrive `<camera>.exr` (RGBA float lineare, alpha premoltiplicato, **non**
  denoisato), `<camera>.png` (sRGB Standard, RGBA, alpha non premoltiplicato) e `render.json`
  (versione bpy, dispositivo realmente usato e nome GPU, spp, seed, secondi per camera, sha256 dei
  file di scena). Con `--denoise` scrive anche `<camera>.denoised.exr` (OIDN) e il PNG è quello
  denoisato; le metriche devono usare l'EXR non denoisato.
- `parity`: per ogni camera con `reference_web/<camera>.png` e `.nohair.png` rende l'alpha con e senza
  capelli, soglia alpha > 0,5, IoU solo testa e con capelli, F-score di bordo (tolleranza 1% della
  diagonale), `parity.json`, `parity.md`, immagini `<camera>.diff.png`. Exit != 0 se un IoU solo
  testa è < 0,99.

- `synth`: soggetto sintetico per il benchmark (Prompt 4). Rende la testa della scena da camere **prospettiche note**
  (rig JSON in `engine/rigs/`: `studio-50mm` = tutte le viste 50 mm equivalenti a 1,6 m; `phone-26mm` = 26 mm equivalenti,
  fattore di crop 6,1, a 0,6 m, prospettiva forte; 2304x3072, 8 camere: front/right/left di costruzione,
  three_quarter_left/right, back, top di validazione, front_reshot rumore con piccola deviazione di posa). Foto JPEG
  qualità 95 su sfondo grigio piatto (pelle emissiva + capelli, composizione su sfondo, nessuna trasparenza) con EXIF
  `FocalLength` e `FocalLengthIn35mmFilm`; scrive `<ruolo>.jpg`, `manifest.json` (`parted-subject/1`, sintetico),
  `ground_truth.json` (`parted-ground-truth/1`) e `geometry.glb` copiato dalla scena. Seed per foto = `--seed` + indice.

### Verità sintetica (`ground_truth.json`)

- Assi come la scena; yaw/pitch come il benchmark (yaw 0 frontale, +90 = camera a destra del soggetto = -X, pitch + = camera
  sopra); `roll_deg` ruota l'up verso la destra camera. Bersaglio = centro del bbox del nodo `head` (o `target` del rig).
- Camere in convenzione **OpenCV** (x destra, y giù, z avanti): `X_cam = R X_scena + t`, pixel = `K X_cam / z`, pixel (0,0) =
  angolo in alto a sinistra del primo pixel. `f_px = focal35 * diagonale_px / 43,27`, pixel quadrati, punto principale al
  centro, nessuna distorsione. Per camera: `K`, `R`, `t`, `focal_px`, `focal35`, `width`, `height`, `position`, angoli, sha256.
- `meters_per_unit = 0,185 m / altezza del viso`; altezza del viso = max y - min y dei vertici del nodo `head` con
  |x| < 2% della larghezza della testa e z > 0 (striscia mediana frontale). Valore e regola sono in `ground_truth.json`.

Test (da dentro `engine/`): `uv run pytest -q` e `uv run ruff check .`.

## Selezione del dispositivo

`auto` = OptiX se disponibile, altrimenti CUDA, altrimenti CPU. `gpu` fallisce se non c'è GPU.
`cpu` forza la CPU. Il dispositivo usato è in `render.json`. Determinismo: seed fisso, nessun
campionamento adattivo, nessun limite di tempo. Due render CPU con lo stesso seed sono identici
bit a bit (test); su GPU il risultato non è garantito uguale a quello CPU.

## Mappature

- Assi: `(x,y,z)_scena -> (x,-z,y)_Blender`. Camera: look-at, fov verticale (sensor fit VERTICAL),
  risoluzione, near/far dalla scena.
- Pelle: `photo_emission`, emissione della texture sRGB `skin_<nodo>.png` (caricata dal file, non
  dall'anteprima nel GLB; estensione REPEAT perché le UV arrivano a u = 1,5), forza 1, vista solo
  dai raggi camera: per gli altri raggi la pelle assorbe, quindi occlude la luce ma non illumina i
  capelli (i colori della foto contengono già l'illuminazione).
- Capelli: i punti di `groom.bin` sono punti di controllo Catmull-Rom; il motore li tessella come lo
  shader web (`apps/web/src/parted/fibreMaterial.ts`: 32 segmenti per filo, 21 con profilo `low`,
  raggio interpolato linearmente) in curve poly con raggio per punto, rese come curve 3D lineari.
  Materiale Principled Hair (Chiang): `color` -> Color diretto (già lineare); `melanin` -> (Melanin,
  Melanin Redness) con `eu + feo = -ln(1 - Melanin)`; Roughness = rugosità longitudinale, Radial
  Roughness = azimutale, IOR, Offset = inclinazione cuticola in radianti, Coat 0.
- Luci (valori three.js r170, unità fisiche): `directional` -> Sun, forza = intensità (misurato: una
  Sun di forza S dà a una superficie diffusa bianca radianza S cos / pi, come three.js);
  `hemisphere` -> mondo con gradiente tra colore terra e cielo secondo la direzione, radianza =
  intensità / pi (esatta per superfici lambertiane). Più emisferi si sommano. Sfondo trasparente
  (film transparent), view transform Standard, look None, display sRGB.

## Limiti noti

- Mappatura luci approssimata: la parità fotometrica non è un requisito della versione 1; la
  pelle emissiva non risponde alle luci, quindi l'illuminazione si vede solo sui capelli.
- Modello pelle temporaneo (`photo_emission`); niente SSS finché non c'è l'albedo fisico (Prompt 5).
- I fili web hanno un raggio minimo in pixel (alpha a copertura); Cycles rende il raggio reale,
  quindi l'IoU con capelli è informativo, non un gate.
- Mitsuba non è incluso (Prompt 5). `bpy` richiede Python 3.13 e ~350 MB.
