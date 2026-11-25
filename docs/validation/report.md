# Parted — report di validazione

Generato: 2026-11-25 00:41 (UTC). I numeri non dipendono dalla data: rieseguire il benchmark sugli stessi input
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
| pelle del viso | `boundary_f` | 0.5643 | 0.5693 | 0.5984 | 0.5218 | 3 |
| pelle del viso | `delta_e2000_mean` | 10.88 | 12.44 | 12.44 | 12.44 | 3 |
| pelle del viso | `delta_e2000_p95` | 34.54 | 34.78 | 37.02 | 37.26 | 3 |
| pelle del viso | `iou` | 0.7498 | 0.7199 | 0.8186 | 0.6998 | 3 |
| pelle del viso | `lpips` | 0.2596 | 0.2882 | 0.2953 | 0.296 | 3 |
| pelle del viso | `ssim` | 0.5763 | 0.5083 | 0.6919 | 0.5082 | 3 |
| landmark del viso | `landmark_err_iod` | 0.0135 | 0.0135 | 0.0135 | 0.0135 | 1 |
| landmark del viso | `landmark_err_iod_stable` | 0.005847 | 0.005847 | 0.005847 | 0.005847 | 1 |
| landmark del viso | `landmark_err_px` | 2.479 | 2.479 | 2.479 | 2.479 | 1 |
| landmark del viso | `landmark_err_px_stable` | 1.074 | 1.074 | 1.074 | 1.074 | 1 |

_Nessuna vista di validazione: nessun rapporto con la soglia di rumore._

### NON CONFRONTABILI — il render mostra il taglio di destinazione, non i capelli attuali

Queste righe sono escluse da medie e rapporti sopra; sono riportate solo per trasparenza.

#### Viste di costruzione (adattamento sulle foto di training: NON è una validazione)

| Regione | Metrica | media | mediana | p95 | peggiore | n |
|---|---|---:|---:|---:|---:|---:|
| sagoma testa (capelli + pelle viso) | `boundary_f` | 0.6418 | 0.6166 | 0.7001 | 0.5993 | 3 |
| sagoma testa (capelli + pelle viso) | `delta_e2000_mean` | 10.36 | 10.79 | 11.65 | 11.74 | 3 |
| sagoma testa (capelli + pelle viso) | `delta_e2000_p95` | 31.01 | 31.01 | 34.17 | 34.53 | 3 |
| sagoma testa (capelli + pelle viso) | `iou` | 0.8935 | 0.8954 | 0.9036 | 0.8805 | 3 |
| sagoma testa (capelli + pelle viso) | `lpips` | 0.3588 | 0.3959 | 0.4204 | 0.4231 | 3 |
| sagoma testa (capelli + pelle viso) | `ssim` | 0.4609 | 0.393 | 0.5905 | 0.3772 | 3 |
| capelli | `boundary_f` | 0.415 | 0.422 | 0.429 | 0.3931 | 3 |
| capelli | `delta_e2000_mean` | 10.49 | 11.14 | 11.16 | 11.16 | 3 |
| capelli | `delta_e2000_p95` | 19.4 | 20.03 | 21.11 | 21.23 | 3 |
| capelli | `iou` | 0.6528 | 0.7132 | 0.7185 | 0.5261 | 3 |
| capelli | `lpips` | 0.2752 | 0.3111 | 0.3234 | 0.3248 | 3 |
| capelli | `orientation_coverage_pct` | 1.175 | 1.713 | 1.801 | 0 | 3 |
| capelli | `orientation_err_deg` | 31.25 | 31.25 | 34.63 | 35 | 2 |
| capelli | `orientation_err_median_deg` | 22.18 | 22.18 | 23.07 | 23.17 | 2 |
| capelli | `orientation_err_p95_deg` | 75.36 | 75.36 | 84.58 | 85.6 | 2 |
| capelli | `ssim` | 0.2762 | 0.2809 | 0.284 | 0.2634 | 3 |
| attaccatura | `delta_e2000_mean` | 17.39 | 16.83 | 19.48 | 19.77 | 3 |
| attaccatura | `delta_e2000_p95` | 34.86 | 32.86 | 38.98 | 39.66 | 3 |
| attaccatura | `lpips` | 0.07828 | 0.07753 | 0.08165 | 0.0821 | 3 |
| attaccatura | `ssim` | 0.2027 | 0.2065 | 0.2142 | 0.1867 | 3 |

## Motore `legacy` — soggetti SINTETICO (demo, non misura su volti reali)

### Viste di costruzione (adattamento sulle foto di training: NON è una validazione)

| Regione | Metrica | media | mediana | p95 | peggiore | n |
|---|---|---:|---:|---:|---:|---:|
| pelle del viso | `boundary_f` | 0.4113 | 0.3835 | 0.55 | 0.2821 | 3 |
| pelle del viso | `delta_e2000_mean` | 11.72 | 12.81 | 12.99 | 13.01 | 3 |
| pelle del viso | `delta_e2000_p95` | 42.36 | 42.39 | 43.06 | 43.14 | 3 |
| pelle del viso | `iou` | 0.7099 | 0.743 | 0.7854 | 0.5965 | 3 |
| pelle del viso | `lpips` | 0.3062 | 0.3336 | 0.3432 | 0.3443 | 3 |
| pelle del viso | `ssim` | 0.53 | 0.4887 | 0.6234 | 0.4631 | 3 |
| landmark del viso | `landmark_err_iod` | 0.01446 | 0.01446 | 0.01446 | 0.01446 | 1 |
| landmark del viso | `landmark_err_iod_stable` | 0.006287 | 0.006287 | 0.006287 | 0.006287 | 1 |
| landmark del viso | `landmark_err_px` | 2.655 | 2.655 | 2.655 | 2.655 | 1 |
| landmark del viso | `landmark_err_px_stable` | 1.155 | 1.155 | 1.155 | 1.155 | 1 |

_Nessuna vista di validazione: nessun rapporto con la soglia di rumore._

### NON CONFRONTABILI — il render mostra il taglio di destinazione, non i capelli attuali

Queste righe sono escluse da medie e rapporti sopra; sono riportate solo per trasparenza.

#### Viste di costruzione (adattamento sulle foto di training: NON è una validazione)

| Regione | Metrica | media | mediana | p95 | peggiore | n |
|---|---|---:|---:|---:|---:|---:|
| sagoma testa (capelli + pelle viso) | `boundary_f` | 0.3269 | 0.2849 | 0.4232 | 0.2574 | 3 |
| sagoma testa (capelli + pelle viso) | `delta_e2000_mean` | 10.85 | 11.33 | 11.7 | 11.74 | 3 |
| sagoma testa (capelli + pelle viso) | `delta_e2000_p95` | 38.56 | 38.63 | 40.18 | 40.35 | 3 |
| sagoma testa (capelli + pelle viso) | `iou` | 0.6814 | 0.6655 | 0.7102 | 0.6635 | 3 |
| sagoma testa (capelli + pelle viso) | `lpips` | 0.4104 | 0.4649 | 0.474 | 0.475 | 3 |
| sagoma testa (capelli + pelle viso) | `ssim` | 0.431 | 0.3754 | 0.5285 | 0.3722 | 3 |
| capelli | `boundary_f` | 0.2503 | 0.1757 | 0.4186 | 0.1296 | 3 |
| capelli | `delta_e2000_mean` | 10.15 | 9.906 | 10.58 | 10.66 | 3 |
| capelli | `delta_e2000_p95` | 26.17 | 25.6 | 30.05 | 30.54 | 3 |
| capelli | `iou` | 0.4246 | 0.4255 | 0.427 | 0.4212 | 3 |
| capelli | `lpips` | 0.3211 | 0.3607 | 0.3829 | 0.3854 | 3 |
| capelli | `orientation_coverage_pct` | 4.393 | 3.706 | 5.6 | 3.663 | 3 |
| capelli | `orientation_err_deg` | 25.3 | 25.03 | 30.98 | 31.64 | 3 |
| capelli | `orientation_err_median_deg` | 21.81 | 18.53 | 30.34 | 31.65 | 3 |
| capelli | `orientation_err_p95_deg` | 60.81 | 62.56 | 67.96 | 68.56 | 3 |
| capelli | `ssim` | 0.2679 | 0.2794 | 0.2835 | 0.2404 | 3 |
| attaccatura | `delta_e2000_mean` | 19.46 | 18.39 | 23.9 | 24.51 | 3 |
| attaccatura | `delta_e2000_p95` | 42.23 | 40.91 | 47.3 | 48.01 | 3 |
| attaccatura | `lpips` | 0.108 | 0.1147 | 0.1171 | 0.1173 | 3 |
| attaccatura | `ssim` | 0.1589 | 0.1464 | 0.1924 | 0.1329 | 3 |

## Geometria — verità SINTETICA (non è una misura su volti reali)

Errori contro la **verità sintetica** (`parted-engine synth` + `parted-bench geometry`): la geometria ricostruita
dall'app è confrontata con la mesh nota da cui sono state renderizzate le foto. Sono risultati SINTETICI, non una
misura su volti reali. Superfici campionate in modo uniforme (seed fisso, 200k punti); **Chamfer** = media delle due
distanze medie al punto più vicino; **HD95** = massimo dei due 95° percentili; in mm con il `meters_per_unit` della
verità. *assoluto* = confronto diretto (stessi assi e origine); *allineato* = dopo la migliore similitudine (scala,
rotazione, traslazione) trovata con ICP simmetrico troncato. *Viso* = nodo `head` davanti al piano delle orecchie;
*testa intera* = tutti i nodi. Pose: errore di rotazione (gradi), di posizione (% della distanza camera-testa) e di
focale (% con focali in pixel normalizzate all'altezza immagine), per ogni camera con `source_photo_role`; il valore
mostrato è il caso peggiore sulle camere. Scala: `raw` confronta direttamente `meters_per_unit`; `fisico` tiene conto
del cambio di unità dato dall'allineamento (`mpu / (scala_allineamento · mpu_verità) - 1`).

| Soggetto | Ricostruzione | Testa assoluto Chamfer / HD95 (mm) | Testa allineato Chamfer / HD95 (mm) | Viso allineato Chamfer / HD95 (mm) | Rotazione max (°) ass. / all. | Posizione max (%) | Focale max (%) | Scala raw / fisica (%) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `phone-26mm` **SINTETICO** | `phone-26mm-v1` | 3.691 / 9.217 | 2.539 / 9.455 | 2.328 / 7.248 | n/d / n/d | n/d | n/d | n/d / n/d |
| `phone-26mm` **SINTETICO** | `phone-26mm-v2` | 1.979 / 4.207 | 1.868 / 4.188 | 1.698 / 3.405 | 3.665 / 2.008 | 3.474 | 0.9635 | 16.48 / 17.51 |
| `studio-50mm` **SINTETICO** | `studio-50mm-v1` | 4.239 / 13.51 | 1.923 / 5.526 | 1.931 / 5.165 | n/d / n/d | n/d | n/d | n/d / n/d |
| `studio-50mm` **SINTETICO** | `studio-50mm-v2` | 1.718 / 3.325 | 1.242 / 2.695 | 1.336 / 2.843 | 3.422 / 2.611 | 5.67 | 0.3785 | 18.68 / 19.24 |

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
