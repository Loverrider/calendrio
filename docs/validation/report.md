# Parted — report di validazione

Generato: 2026-11-23 17:25 (UTC). I numeri non dipendono dalla data: rieseguire il benchmark sugli stessi input
produce JSON identici (`docs/validation/subjects/*.json`).

## Soggetti inclusi

| Soggetto | Tipo | Motore | Stato capelli del render | Bilanciamento bianco | Viste |
|---|---|---|---|---|---|
| `demo-synthetic` | **SINTETICO** | fibres | middle_part_cut | no | construction:front, construction:left, construction:right |
| `demo-synthetic` | **SINTETICO** | legacy | middle_part_cut | no | construction:front, construction:left, construction:right |

> **Nessun soggetto reale misurato**: i numeri sotto riguardano solo il demo SINTETICO e
> non sono una misura di accuratezza su volti reali.

## Motore `fibres` — soggetti SINTETICO (demo, non misura su volti reali)

### Viste di costruzione (adattamento sulle foto di training: NON è una validazione)

| Regione | Metrica | media | mediana | p95 | peggiore | n |
|---|---|---:|---:|---:|---:|---:|
| pelle del viso | `boundary_f` | 0.517 | 0.506 | 0.5769 | 0.4603 | 3 |
| pelle del viso | `delta_e2000_mean` | 11.31 | 11.78 | 11.87 | 11.88 | 3 |
| pelle del viso | `delta_e2000_p95` | 35.05 | 34.44 | 39.54 | 40.11 | 3 |
| pelle del viso | `iou` | 0.7073 | 0.6804 | 0.7784 | 0.6522 | 3 |
| pelle del viso | `lpips` | 0.27 | 0.2827 | 0.2882 | 0.2888 | 3 |
| pelle del viso | `ssim` | 0.5438 | 0.515 | 0.5931 | 0.5147 | 3 |
| landmark del viso | `landmark_err_iod` | 0.01311 | 0.01311 | 0.01311 | 0.01311 | 1 |
| landmark del viso | `landmark_err_iod_stable` | 0.00743 | 0.00743 | 0.00743 | 0.00743 | 1 |
| landmark del viso | `landmark_err_px` | 2.407 | 2.407 | 2.407 | 2.407 | 1 |
| landmark del viso | `landmark_err_px_stable` | 1.365 | 1.365 | 1.365 | 1.365 | 1 |

_Nessuna vista di validazione: nessun rapporto con la soglia di rumore._

### NON CONFRONTABILI — il render mostra il taglio di destinazione, non i capelli attuali

Queste righe sono escluse da medie e rapporti sopra; sono riportate solo per trasparenza.

#### Viste di costruzione (adattamento sulle foto di training: NON è una validazione)

| Regione | Metrica | media | mediana | p95 | peggiore | n |
|---|---|---:|---:|---:|---:|---:|
| sagoma testa (capelli + pelle viso) | `boundary_f` | 0.4961 | 0.472 | 0.592 | 0.4108 | 3 |
| sagoma testa (capelli + pelle viso) | `delta_e2000_mean` | 10.74 | 10.54 | 11.52 | 11.62 | 3 |
| sagoma testa (capelli + pelle viso) | `delta_e2000_p95` | 31.54 | 30.09 | 37.41 | 38.22 | 3 |
| sagoma testa (capelli + pelle viso) | `iou` | 0.8637 | 0.8546 | 0.8842 | 0.8491 | 3 |
| sagoma testa (capelli + pelle viso) | `lpips` | 0.3731 | 0.396 | 0.4291 | 0.4328 | 3 |
| sagoma testa (capelli + pelle viso) | `ssim` | 0.4383 | 0.3979 | 0.5242 | 0.3788 | 3 |
| capelli | `boundary_f` | 0.3536 | 0.3516 | 0.362 | 0.3461 | 3 |
| capelli | `delta_e2000_mean` | 10.05 | 9.407 | 11.21 | 11.41 | 3 |
| capelli | `delta_e2000_p95` | 18.9 | 19.15 | 20.19 | 20.31 | 3 |
| capelli | `iou` | 0.6151 | 0.6835 | 0.6869 | 0.4745 | 3 |
| capelli | `lpips` | 0.2808 | 0.3154 | 0.3314 | 0.3332 | 3 |
| capelli | `orientation_coverage_pct` | 1.938 | 2.419 | 3.298 | 0 | 3 |
| capelli | `orientation_err_deg` | 33.58 | 33.58 | 37.73 | 38.2 | 2 |
| capelli | `orientation_err_median_deg` | 29.88 | 29.88 | 34.59 | 35.11 | 2 |
| capelli | `orientation_err_p95_deg` | 76.53 | 76.53 | 83.85 | 84.66 | 2 |
| capelli | `ssim` | 0.2913 | 0.2841 | 0.3246 | 0.2607 | 3 |
| attaccatura | `delta_e2000_mean` | 17.41 | 17.34 | 18.1 | 18.18 | 3 |
| attaccatura | `delta_e2000_p95` | 35.46 | 36.79 | 37.65 | 37.75 | 3 |
| attaccatura | `lpips` | 0.07701 | 0.07826 | 0.08079 | 0.08107 | 3 |
| attaccatura | `ssim` | 0.236 | 0.2212 | 0.2652 | 0.2168 | 3 |

## Motore `legacy` — soggetti SINTETICO (demo, non misura su volti reali)

### Viste di costruzione (adattamento sulle foto di training: NON è una validazione)

| Regione | Metrica | media | mediana | p95 | peggiore | n |
|---|---|---:|---:|---:|---:|---:|
| pelle del viso | `boundary_f` | 0.2714 | 0.2352 | 0.381 | 0.1817 | 3 |
| pelle del viso | `delta_e2000_mean` | 11.75 | 11.94 | 12.61 | 12.68 | 3 |
| pelle del viso | `delta_e2000_p95` | 38.26 | 38.62 | 42.65 | 43.1 | 3 |
| pelle del viso | `iou` | 0.5482 | 0.4749 | 0.6983 | 0.4467 | 3 |
| pelle del viso | `lpips` | 0.3215 | 0.3331 | 0.3458 | 0.3472 | 3 |
| pelle del viso | `ssim` | 0.545 | 0.5364 | 0.5867 | 0.5064 | 3 |
| landmark del viso | `landmark_err_iod` | 0.01593 | 0.01593 | 0.01593 | 0.01593 | 1 |
| landmark del viso | `landmark_err_iod_stable` | 0.007719 | 0.007719 | 0.007719 | 0.007719 | 1 |
| landmark del viso | `landmark_err_px` | 2.926 | 2.926 | 2.926 | 2.926 | 1 |
| landmark del viso | `landmark_err_px_stable` | 1.418 | 1.418 | 1.418 | 1.418 | 1 |

_Nessuna vista di validazione: nessun rapporto con la soglia di rumore._

### NON CONFRONTABILI — il render mostra il taglio di destinazione, non i capelli attuali

Queste righe sono escluse da medie e rapporti sopra; sono riportate solo per trasparenza.

#### Viste di costruzione (adattamento sulle foto di training: NON è una validazione)

| Regione | Metrica | media | mediana | p95 | peggiore | n |
|---|---|---:|---:|---:|---:|---:|
| sagoma testa (capelli + pelle viso) | `boundary_f` | 0.2869 | 0.2662 | 0.3563 | 0.2282 | 3 |
| sagoma testa (capelli + pelle viso) | `delta_e2000_mean` | 14.87 | 15.16 | 17.77 | 18.06 | 3 |
| sagoma testa (capelli + pelle viso) | `delta_e2000_p95` | 40.39 | 40.99 | 41.82 | 41.91 | 3 |
| sagoma testa (capelli + pelle viso) | `iou` | 0.6131 | 0.6249 | 0.6394 | 0.5735 | 3 |
| sagoma testa (capelli + pelle viso) | `lpips` | 0.4634 | 0.5054 | 0.5461 | 0.5506 | 3 |
| sagoma testa (capelli + pelle viso) | `ssim` | 0.4161 | 0.3712 | 0.5012 | 0.3614 | 3 |
| capelli | `boundary_f` | 0.1321 | 0.07963 | 0.2929 | 0 | 3 |
| capelli | `delta_e2000_mean` | 17.39 | 17.32 | 24.5 | 25.29 | 3 |
| capelli | `delta_e2000_p95` | 33.74 | 38.1 | 42.01 | 42.44 | 3 |
| capelli | `iou` | 0.1266 | 0.08147 | 0.2765 | 0 | 3 |
| capelli | `lpips` | 0.3609 | 0.4204 | 0.4397 | 0.4419 | 3 |
| capelli | `orientation_coverage_pct` | 3.901 | 5.052 | 5.483 | 1.121 | 3 |
| capelli | `orientation_err_deg` | 40.92 | 34.79 | 52.37 | 54.33 | 3 |
| capelli | `orientation_err_median_deg` | 40.37 | 32.74 | 55.05 | 57.53 | 3 |
| capelli | `orientation_err_p95_deg` | 80.61 | 82.71 | 86.45 | 86.86 | 3 |
| capelli | `ssim` | 0.2364 | 0.235 | 0.2609 | 0.2103 | 3 |
| attaccatura | `delta_e2000_mean` | 13.3 | 10.29 | 19.68 | 20.73 | 3 |
| attaccatura | `delta_e2000_p95` | 30.45 | 29.31 | 37.81 | 38.75 | 3 |
| attaccatura | `lpips` | 0.1044 | 0.105 | 0.1129 | 0.1138 | 3 |
| attaccatura | `ssim` | 0.2015 | 0.2155 | 0.2386 | 0.1477 | 3 |

## Come leggere le metriche

Per ogni vista (foto reale) e per ogni regione il benchmark confronta la foto con il render (o, per la
soglia di rumore, con un secondo scatto reale). Le regioni vengono dalla segmentazione MediaPipe
(multiclasse) applicata sia alla foto sia al render: **sagoma testa** = capelli ∪ pelle del viso,
**capelli**, **pelle del viso**, **attaccatura** = fascia dove capelli e pelle (dilatati) si incontrano,
larga il 3% dell'altezza del riquadro della pelle del viso. Le metriche fotometriche sono calcolate nella
maschera della foto ∩ foreground del render, dopo l'allineamento 2D del render sulla foto.

- `lpips`: distanza percettiva LPIPS (rete AlexNet), calcolata con le due immagini mascherate sulla regione.
  0 = identiche; valori più alti = più diverse. Dipende dall'area della regione (le regioni piccole sono ritagliate).
- `ssim`: similarità strutturale (SSIM, finestra 7x7) mediata sulla maschera. 1 = identiche.
- `delta_e2000_mean`, `delta_e2000_p95`: differenza di colore ΔE2000 in CIELAB, media e 95° percentile sui pixel
  della maschera. ΔE ≈ 1 è appena percettibile. Il bilanciamento del bianco (da foto del cartoncino grigio) è applicato
  solo alle foto reali e solo se il soggetto ha una `gray_card`; altrimenti nessun bilanciamento (segnalato nel JSON).
- `iou`: intersezione su unione della maschera (sagoma) tra foto e render. 1 = sagome coincidenti.
- `boundary_f`: F-score del contorno con tolleranza pari all'1% della diagonale dell'immagine. 1 = contorni coincidenti.
- `landmark_err_px` / `landmark_err_iod`: distanza media dei 468 landmark del viso tra foto e render dopo l'allineamento,
  in pixel e divisa per la distanza inter-oculare della foto (adimensionale). Con allineamento basato sui landmark questo
  valore è un residuo, non un errore indipendente (vedi Limiti); `_stable` indica il sottoinsieme usato per l'allineamento.
- `orientation_err_deg`: errore angolare (mod 180°) dell'orientamento dei capelli, da un banco di filtri di Gabor
  (16 orientazioni, 2 scale) sulla luminanza dentro la regione capelli; pesato con il minimo delle confidenze dei due
  campi e valutato solo dove entrambe le confidenze superano una soglia fissa. `orientation_coverage_pct` è la
  percentuale di pixel dei capelli in cui il confronto è stato possibile. Mediana e p95 sono in `_median_deg` / `_p95_deg`.

Le colonne sono: media, mediana, 95° percentile e caso peggiore (massimo per gli errori, minimo per
`ssim`, `iou`, `boundary_f` e copertura) sulle viste di quel gruppo; `n` è il numero di campioni.

### Rapporto con la soglia di rumore

La **soglia di rumore** è la stessa metrica calcolata tra due scatti reali della stessa posa a pochi secondi di
distanza: è il limite inferiore misurabile (la variabilità di una foto reale). Il rapporto
`errore_validazione / soglia_rumore` si calcola per soggetto, regione e metrica sulla forma "errore" della metrica
(`1 - ssim`, `1 - iou`, `1 - boundary_f`, le altre così come sono), con la media delle viste di validazione al
numeratore. **1,0 = il render è indistinguibile dalla variabilità di uno scatto reale**; valori maggiori indicano
quanto il render è peggiore di un secondo scatto. Il rapporto esiste solo per i soggetti che hanno sia viste di
validazione sia il ri-scatto frontale.

## Limiti

- **Pose nominali**: i render sono alle pose nominali (angoli dichiarati nel manifest o stimati), non alla posa reale
  della camera: parte dell'errore è errore di posa, non di modello (la posa precisa arriva con il prompt 4).
- **Allineamento solo 2D**: render e foto sono allineati con una similarità 2D (scala, rotazione, traslazione) da landmark
  stabili o, in alternativa, dalle maschere della testa; non si corregge la prospettiva né la rotazione 3D.
  Per i profili e le viste 3/4 oltre 50° di yaw, o la nuca/vista alta, i landmark non sono usati.
- **Landmark**: se l'allineamento usa i landmark, l'errore sugli stessi punti è un residuo e sottostima l'errore vero;
  guardare i 468 punti e non solo il sottoinsieme stabile.
- **Il demo sintetico non ha viste di validazione**: i soggetti SINTETICI producono solo le viste di costruzione (adattamento,
  non validazione) e nessun rapporto con la soglia di rumore. Nessuna capacità può essere dichiarata *validata* senza almeno 5
  soggetti reali.
- **Capelli**: se il render mostra il taglio di destinazione (Middle Part) e non i capelli attuali, le metriche di capelli,
  attaccatura e sagoma testa non sono confrontabili e sono riportate a parte, fuori da medie e rapporti.
- La segmentazione ha errori propri (maschere = stime del modello MediaPipe); le regioni piccole (attaccatura) sono rumorose.
- Misure per soggetto: con pochi soggetti media/mediana/p95 non sono stime statistiche robuste.
