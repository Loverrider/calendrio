# Protocollo di acquisizione per la validazione di Parted

Questo documento dice come fotografare un soggetto per misurare quanto i render di Parted si avvicinano
alla realtà (vedi `docs/PIANO-10-PROMPT.md`, sezione 0, e `docs/validation/README.md`).
Le foto dei volti sono **dati biometrici** (GDPR art. 9): restano fuori dal repository, solo con consenso scritto.

## 1. Cosa serve (checklist del materiale)

- [ ] Fotocamera o telefono con **obiettivo normale/tele** (non il grandangolo da selfie), treppiede o un aiutante.
- [ ] **Tavola ChArUco A4** stampata (vedi sezione 3).
- [ ] **Cartoncino grigio neutro 18%** oppure un foglio bianco opaco (per il bilanciamento del bianco).
- [ ] Sfondo semplice e uniforme (parete chiara o telo), sedia girevole o segni a terra per le rotazioni.
- [ ] Modulo di consenso firmato (sezione 8).
- [ ] Metro o righello per misurare la tavola stampata e la distanza.

## 2. Foto da scattare

Una cartella per soggetto, un file per ruolo. Il ruolo è quello scritto nel `manifest.json`.

### 2.1 Obbligatorie (costruzione del modello)

| Ruolo | `use` | Posa |
|---|---|---|
| `front` | `construction` | Frontale, sguardo in camera, testa dritta |
| `right` | `construction` | Profilo destro (camera a 90° sul lato destro del soggetto) |
| `left` | `construction` | Profilo sinistro (camera a 90° sul lato sinistro) |

### 2.2 Validazione (MAI usate per costruire il modello)

| Ruolo | `use` | Posa |
|---|---|---|
| `three_quarter_left` | `validation` | 3/4 sinistro (circa 45°) |
| `three_quarter_right` | `validation` | 3/4 destro (circa 45°) |
| `back` | `validation` | Nuca (spalle alla camera) |
| `top` | `validation` | Vista alta (camera sopra la testa, inclinata verso il basso, soggetto seduto) |

- [ ] Una foto di validazione non deve mai comparire anche come foto di costruzione (il validatore lo controlla).
- [ ] Scrivere gli angoli nominali (`nominal_yaw_deg`, `nominal_pitch_deg`) nel manifest: il benchmark usa pose nominali.

### 2.3 Soglia di rumore

- [ ] **Ri-scatto frontale** (`front_reshot`, `use: noise_floor`): subito dopo la frontale, a pochi secondi, stessa posa,
  stessa luce, stessa distanza, **senza muovere la camera**. Il soggetto può riposizionarsi leggermente come farebbe
  tra due scatti normali: è proprio la variabilità che si vuole misurare.

### 2.4 Calibrazione

- [ ] `charuco` (`use: calibration`): la tavola ChArUco tenuta **all'altezza del viso**, a circa la stessa distanza del
  soggetto, piana e **inclinata di 20–40° rispetto alla camera** (una tavola perfettamente frontale non permette di
  separare focale e distanza), con tutta la tavola nell'inquadratura. Stesso zoom e stessa camera delle foto
  del soggetto.
- [ ] `gray_card` (`use: calibration`): il cartoncino grigio (o il foglio bianco) tenuto all'altezza del viso **sotto la
  stessa luce**, che riempie la parte centrale dell'inquadratura (il benchmark usa il 30% centrale).
- [ ] (opzionale) `strand` (`use: calibration`): macro di una ciocca, per lo studio dei capelli.

## 3. Tavola ChArUco

- Dizionario ArUco: **`DICT_5X5_100`**
- Scacchiera: **7 x 5 quadrati** (24 angoli interni), quadrato **35 mm**, marcatore **26 mm**
- Pagina: **A4 orizzontale**, 300 dpi, tavola centrata (245 x 175 mm)

Generare il file stampabile:

```powershell
uv run --project tools/bench parted-bench charuco --out board.png
```

- [ ] Stampare **al 100%** (nessun "adatta alla pagina"), su carta opaca, e incollarla su una superficie rigida e piana.
- [ ] Misurare un quadrato con il righello e annotare la misura reale (nel campo `capture.notes`): la scala metrica
  dipende da questo valore. Impostare `scale_reference` a `charuco-a4` se la tavola è presente in una foto `charuco`.

## 4. Luce

- [ ] Luce **diffusa e uniforme** (finestra con tenda sottile, cielo coperto, due lampade con diffusore ai lati).
- [ ] **Niente luce laterale forte** né controluce, **niente flash**, niente sole diretto sul viso.
- [ ] Stessa luce per tutte le foto del soggetto (compresi cartoncino grigio e tavola). Niente cambi di finestra o di lampade.
- [ ] Esposizione manuale o bloccata (AE/AF lock), bilanciamento del bianco automatico ma uguale per tutte le foto.

## 5. Distanza e ottica

- [ ] Distanza camera-soggetto **almeno 1,5 m** (meglio 2 m) per ridurre la distorsione prospettica.
- [ ] Focale equivalente **tra 50 e 85 mm** (full frame). Su telefono: teleobiettivo 2x/3x, **mai il grandangolo né la fotocamera
  frontale da selfie**. Non cambiare zoom tra le foto.
- [ ] Camera all'altezza degli occhi, **su treppiede** o tenuta da un aiutante; stessa altezza per le viste orizzontali.
- [ ] Soggetto che riempie circa il 60-70% dell'altezza dell'inquadratura, con spazio sopra la testa.
- [ ] Per le rotazioni, ruotare il **soggetto** (sedia girevole) lasciando ferma camera e luce.

## 6. Soggetto

- [ ] **Capelli asciutti**, pettinati come nella foto che si vuole misurare, niente cappelli, fermagli o occhiali.
- [ ] Fronte e orecchie visibili se possibile, viso neutro, bocca chiusa.
- [ ] **Nessun filtro, nessuna modalità "bellezza"**, nessun ritocco, nessun HDR aggressivo, nessuna modalità ritratto
  (sfocatura sintetica). Disattivare anche la "scena" automatica.

## 7. Formato dei file e cartelle

- [ ] Salvare i **file originali** della camera (JPEG, o RAW più JPEG) **con l'EXIF** intatto (focale, ISO, orientamento).
- [ ] Il benchmark legge JPEG, PNG, WebP e TIFF. **HEIC non è supportato**: su iPhone impostare
  *Impostazioni > Fotocamera > Formati > Più compatibile* (JPEG), oppure esportare in JPEG a qualità massima. Conservare
  comunque gli originali.
- [ ] Non ridimensionare né ritagliare le foto.

I dati reali vivono **fuori dal repository**, nella cartella indicata dalla variabile d'ambiente `PARTED_DATA_DIR`:

```
PARTED_DATA_DIR\               (esempio: D:\PartedData)
  subjects\
    s001-abc\                  (id pseudonimo, mai il nome della persona)
      manifest.json
      front.jpg  right.jpg  left.jpg  front_reshot.jpg
      three_quarter_left.jpg  three_quarter_right.jpg  back.jpg  top.jpg
      charuco.jpg  gray_card.jpg
      consent\                 (modulo firmato, scansione; non viene mai letto dal tool)
```

Il formato del `manifest.json` è `parted-subject/1` (schema in `tools/bench/schema/parted-subject-1.schema.json`).
Esempio completo: `tools/bench/subjects/demo-synthetic/manifest.json`. Schema sintetico:

```json
{
  "schema": "parted-subject/1",
  "subject_id": "s001-abc",
  "synthetic": false,
  "consent": { "given": true, "date": "2026-11-24", "scope": ["benchmark"] },
  "capture": { "device": "modello camera", "date": "2026-11-24", "notes": "quadrato tavola misurato: 35.0 mm" },
  "scale_reference": "charuco-a4",
  "photos": [
    { "file": "front.jpg", "role": "front", "use": "construction", "nominal_yaw_deg": 0, "nominal_pitch_deg": 0 },
    { "file": "right.jpg", "role": "right", "use": "construction", "nominal_yaw_deg": 90 },
    { "file": "left.jpg", "role": "left", "use": "construction", "nominal_yaw_deg": -90 },
    { "file": "front_reshot.jpg", "role": "front_reshot", "use": "noise_floor", "nominal_yaw_deg": 0 },
    { "file": "three_quarter_left.jpg", "role": "three_quarter_left", "use": "validation", "nominal_yaw_deg": 45 },
    { "file": "gray_card.jpg", "role": "gray_card", "use": "calibration" },
    { "file": "charuco.jpg", "role": "charuco", "use": "calibration" }
  ]
}
```

Ruoli ammessi: `front`, `right`, `left`, `front_reshot`, `three_quarter_left`, `three_quarter_right`, `back`, `top`,
`gray_card`, `charuco`, `strand`. Usi ammessi: `construction`, `validation`, `noise_floor`, `calibration`.
`sha256` è facoltativo ma consigliato (lo scrive il validatore).

### Validare il soggetto

```powershell
$env:PARTED_DATA_DIR = "D:\PartedData"
uv run --project tools/bench parted-bench validate "$env:PARTED_DATA_DIR\subjects\s001-abc" --fill-sha
uv run --project tools/bench parted-bench validate "$env:PARTED_DATA_DIR\subjects\s001-abc"
```

Il validatore controlla lo schema, che i file esistano e siano leggibili, gli sha256, e le regole: esattamente una foto
`construction` per `front`, `right` e `left`; un soggetto reale richiede `consent.given = true`; una foto di validazione
non può essere anche di costruzione. Esce con codice diverso da 0 e messaggi chiari se qualcosa non va.
Per dichiarare una capacità **validata** servono almeno **5 soggetti reali**.

## 8. Modulo di consenso (TEMPLATE)

> **Questo è un modello da far rivedere da un professionista (DPO o legale) prima dell'uso. Non è una consulenza legale.**

---

**CONSENSO AL TRATTAMENTO DEI DATI BIOMETRICI PER SCOPI DI TEST**

**Titolare del trattamento:** [nome e contatti del titolare]

Io sottoscritto/a ______________________ (nome e cognome), nato/a il ____________, dichiaro di aver ricevuto
l'informativa e acconsento **liberamente ed esplicitamente** (art. 9, par. 2, lett. a, GDPR) al trattamento delle mie
fotografie del volto e della testa, che costituiscono dati biometrici.

1. **Finalità.** Le foto sono usate esclusivamente per misurare e migliorare l'accuratezza del software Parted
   (confronto tra foto reali e immagini generate dal software, "benchmark"). Non vengono usate per identificarmi, per
   profilazione, per pubblicità né cedute a terzi.
2. **Dati trattati.** Fotografie (testa e capelli, da più angolazioni), dati EXIF delle foto, un identificativo
   pseudonimo (`subject_id`), data e ambito del consenso. Il mio nome non compare nei file di lavoro.
3. **Dove e come.** Le foto sono conservate **solo in locale** su un supporto del titolare, **fuori dal repository del
   software** e senza caricamento online. Nei report pubblicati compaiono solo **numeri aggregati**, mai le mie immagini.
4. **Conservazione.** Le foto sono conservate fino al ____________ (es. 24 mesi) o fino alla fine del progetto di
   validazione, se prima; poi sono cancellate in modo sicuro.
5. **Diritti.** Posso in ogni momento accedere ai miei dati, chiederne la rettifica o la **cancellazione**, limitare il
   trattamento e **revocare il consenso** senza conseguenze, scrivendo a [contatto]. La revoca comporta la cancellazione
   delle foto; i numeri già aggregati in modo anonimo nei report possono non essere separabili.
6. **Reclamo.** Posso proporre reclamo all'autorità di controllo (Garante per la protezione dei dati personali).
7. **Ambito del consenso** (barrare): [ ] benchmark interno   [ ] altro: ______________________

Luogo e data: ______________________      Firma: ______________________

---

### Regole di conservazione e cancellazione

- [ ] Una cartella per soggetto, con il modulo firmato in `consent\`; nessuna foto reale su cloud, e-mail o repository.
- [ ] Backup solo cifrati e sotto il controllo del titolare; stesse scadenze di conservazione.
- [ ] Alla scadenza o alla revoca: cancellare l'intera cartella del soggetto (e i backup) e i file
  `docs/validation/subjects/<id>.*.json` che lo riguardano, poi rigenerare il report (`parted-bench report`).
- [ ] Registrare data e motivo della cancellazione in un registro separato (senza dati personali).
