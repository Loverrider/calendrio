# Parted · Piano in 10 prompt verso il fotorealismo misurato e la pubblicazione online

Data: 2026-11-23 · Prodotto: **Parted** (testa 3D + capelli da foto, prova del Middle Part con taper).
Decisioni dell'utente: tenere solo Parted e rimuovere il Facial Digital Twin; motore **ibrido**
(motore di riferimento offline in locale + motore real-time nel browser calibrato su di esso).

Ogni prompt va dato in ordine, uno per sessione o di seguito nella stessa. Ognuno è autosufficiente:
rimanda a questo file per principi, architettura e gate comuni. **Non si passa al prompt successivo
se il gate del precedente non è verde.**

---

## 0. Principi comuni (valgono per tutti i prompt)

### Cosa significa "accuratezza al 100%"
Un'immagine "identica alla realtà" al 100% non è dimostrabile né raggiungibile in senso letterale:
con tre foto la nuca, la parte alta del cranio e i capelli coperti non sono osservati, e il taglio
"dopo" non esiste ancora. Per questo il progetto usa una definizione **operativa e misurabile**:

> **Soglia di rumore (noise floor).** Si scattano due foto reali della stessa persona, nella stessa
> posa, a pochi secondi di distanza. La differenza tra le due (LPIPS, ΔE2000, IoU della sagoma, errore
> dei landmark) è il limite inferiore misurabile. L'obiettivo è che il render, confrontato con una
> foto reale **non usata per costruire il modello** (vista di validazione), abbia un errore il più
> vicino possibile a questa soglia, per ogni regione (pelle del viso, capelli, attaccatura, sagoma).
> Il rapporto `errore_render / soglia_rumore` è la metrica guida (1,0 = indistinguibile dalla
> variabilità di uno scatto reale).

Regole che ne derivano:
- Nessuna accuratezza dichiarata senza misura; riportare media, mediana, p95 e caso peggiore.
- Ogni regione del modello ha uno stato: **osservata** (≥2 viste), **osservata 1 vista**, **stimata**.
  Le zone stimate restano marcate nei dati e, dove serve, nell'interfaccia.
- Nessuna alterazione silenziosa: conversioni di colore, riduzioni di dettaglio, LOD sono esplicite.
- Niente IA generativa che "inventa" pixel sul risultato finale (rischio di alterare identità e forma).
  Se mai aggiunta, solo opzionale, spenta di default, etichettata e misurata a parte.
- Prototipo ≠ funzionalità completa: in `docs/STATUS.md` ogni capacità è *operativa*, *sperimentale*
  o *validata* (validata = misurata su soggetti reali con il protocollo del prompt 2).

### Architettura ibrida (decisa)
```
 foto + protocollo ──► browser (Parted, TS/Three.js, worker)            ◄── percorso online
                        pose camere · geometria · colore · groom · render real-time
                                   │  esporta  parted-scene/1  (glTF 2.0 + scene.json + curve)
                                   ▼
 motore di riferimento locale (engine/, Python)                         ◄── solo in locale
   Blender Cycles (bpy, path tracing, Principled Hair BSDF, SSS random walk) = "verità" visiva
   Mitsuba 3 (rendering differenziabile) = stima di luce e albedo, verifiche inverse
   produce: render di riferimento, LUT e parametri calibrati, scene sintetiche con ground truth
                                   │  LUT / parametri / test di parità
                                   ▼
 motore web calibrato (WebGL 2, WebGPU solo se misurato utile) ──► sito statico online
```
- Il motore locale serve a: (a) definire il riferimento fotorealistico, (b) generare scene sintetiche
  con ground truth nota per i test, (c) calibrare il motore web (LUT, parametri), (d) render HD locali.
- Tutto ciò che va calcolato **per ogni utente online** deve avere un'implementazione nel browser,
  verificata contro il motore locale (test di parità). Un eventuale render su server GPU è una
  decisione separata (prompt 9), da prendere solo con i numeri e con l'ok dell'utente.

### Dati, privacy, licenze
- Le foto dei volti sono dati biometrici (GDPR art. 9). Dati reali **mai nel repository**: cartella
  esterna indicata da `PARTED_DATA_DIR` (es. `D:\PartedData`), con consenso registrato per soggetto.
- Online l'elaborazione resta sul dispositivo; nessun upload senza consenso esplicito.
- Ogni modello, dataset o libreria nuova deve avere licenza compatibile con la pubblicazione online
  (anche commerciale). Esclusi salvo ok esplicito dell'utente: FLAME, FaceScape, modelli insightface
  e simili a uso non commerciale. Ogni dipendenza nuova va fissata a versione esatta.

### Gate comune (fine di ogni prompt)
1. `npm --prefix apps/web run typecheck`, `npm --prefix apps/web test -- --run`, `npm --prefix apps/web run build`: 0 errori.
2. `node tests/e2e/parted.js` verde (preview su 127.0.0.1:4173); dal prompt 3 anche `uv run pytest` in `engine/`.
3. Dal prompt 2: benchmark rieseguito, `docs/validation/report.md` aggiornato con il confronto
   rispetto al prompt precedente (nessuna regressione non spiegata).
4. `docs/STATUS.md` aggiornato onestamente; ADR in `docs/adr/` per ogni scelta difficile da invertire.
5. Commit sul branch di lavoro con messaggio descrittivo (push solo se richiesto).
6. Report finale: cosa è cambiato, file chiave, agenti usati, risultati di test e metriche, limiti.

---

## Prompt 1 — Pulizia: solo Parted, baseline congelata

```
Esegui il Prompt 1 di docs/PIANO-10-PROMPT.md (leggi prima la sezione 0).

OBIETTIVO: il repository contiene solo Parted, compila, i test passano, e la qualità attuale è
congelata come baseline.

1. Sicurezza prima di cancellare: committa lo stato attuale così com'è ("chore: snapshot before
   removing the facial digital twin") e crea il tag locale archive/fdt-final. Niente push.
2. Mappa le dipendenze (Explore): cosa importano apps/web/src/main.tsx e apps/web/src/parted/** fuori
   da parted/ (stili, font, public/assets, useIntakeMotion, motion-start.js, ecc.). Ciò che Parted usa
   resta; il resto del Facial Digital Twin va rimosso.
3. Rimuovi: services/, packages/, requirements.txt, data/ (demo FDT), script FDT (bootstrap.sh,
   fdt_admin.py, fetch_public_data.py, make_demo_data.py, run_demo.sh, validate_synthetic.py,
   run_all_tests.sh se solo FDT), infra/ FDT (il Dockerfile verrà rifatto nel prompt 10),
   docs FDT (ARCHITECTURE, REGISTRATION, modules, validation, screenshots FDT), in apps/web
   App.tsx, components/, api/, core/, store/, viewer/, workbench.css e relativi test non usati da
   Parted, dipendenze npm non più usate (es. zustand se inutilizzato), tests/e2e/run.js e
   registration.js, job CI dedicati all'FDT. Aggiorna .gitignore.
4. Riscrivi README.md (solo Parted), docs/STATUS.md (stato reale di Parted: operativo/sperimentale/
   validato), AGENTS.md se cita l'FDT. Mantieni docs/parted-hair.md.
5. Baseline: esegui PARTED_CAPTURE=1 node tests/e2e/parted.js e copia i PNG di riferimento (ridotti,
   < 5 MB totali) in docs/baseline/ con un README che indica commit, GPU e data.
6. Aggiorna la memoria del progetto: il prodotto è Parted, l'FDT è archiviato nel tag.

GATE: gate comune punti 1, 2, 4, 5; git grep -i "fdt_\|digital twin" senza risultati fuori da
docs/PIANO-10-PROMPT.md; riporta dimensione del bundle prima/dopo.
```

## Prompt 2 — Definire e misurare l'accuratezza (protocollo, dati, benchmark)

```
Esegui il Prompt 2 di docs/PIANO-10-PROMPT.md (leggi prima la sezione 0).

OBIETTIVO: esiste un modo riproducibile per misurare quanto ogni render si avvicina a foto reali,
e la baseline attuale è misurata.

1. docs/CAPTURE.md — protocollo di acquisizione:
   - obbligatorie: frontale, profilo sinistro, profilo destro (come oggi);
   - validazione (mai usate per costruire il modello): 3/4 sinistro, 3/4 destro, nuca, vista alta;
   - coppia "ri-scatto" della frontale a pochi secondi per la soglia di rumore;
   - tavola ChArUco stampata A4 (intrinseci e scala metrica) e cartoncino grigio/foglio bianco
     (bilanciamento del bianco); indicazioni su luce, distanza, capelli asciutti, nessun filtro;
   - modulo di consenso (testo) e regole di conservazione/cancellazione.
2. Dataset fuori dal repository in PARTED_DATA_DIR: una cartella per soggetto con manifest.json
   (ruolo di ogni foto, sha256, EXIF utili, consenso sì/no, note). Validatore del manifest.
3. tools/bench (Python con uv, versioni esatte): dato un soggetto e i render alle stesse pose,
   calcola per regione (pelle viso, capelli, attaccatura, sagoma; maschere da segmentazione):
   LPIPS e SSIM mascherati, ΔE2000 in CIELAB dopo bilanciamento del bianco, IoU e F-score di bordo
   della sagoma, errore landmark (px e, con scala, mm), errore angolare dell'orientamento dei
   capelli (campi di Gabor). Riporta media, mediana, p95, caso peggiore e rapporto con la soglia
   di rumore. Output: docs/validation/report.md + report.json.
4. Esportazione render alle pose delle viste di validazione via Playwright (per ora pose
   approssimate da MediaPipe; il prompt 4 le renderà precise). Tutto in locale, nessuna origine esterna.
5. Esegui la baseline sul set demo (marcato SINTETICO) e FERMATI per chiedermi le foto reali di
   almeno 1 soggetto secondo il protocollo; quando le fornisco, misura anche quelle.
   Per dichiarare una capacità "validata" serviranno almeno 5 soggetti.

GATE: gate comune; il benchmark rieseguito due volte dà numeri identici; report con baseline.
```

## Prompt 3 — Formato scena condiviso e motore di riferimento locale

```
Esegui il Prompt 3 di docs/PIANO-10-PROMPT.md (leggi prima la sezione 0).

OBIETTIVO: la stessa scena Parted si renderizza identica in geometria nel browser e in un path
tracer locale, attraverso un formato di scena versionato.

1. ADR 0001 (motore ibrido) e ADR 0002 (formato scena e convenzioni: metri, destrorso, +Y in alto,
   convenzioni camera, spazio colore lineare Rec.709, tone mapping unico condiviso).
2. Formato parted-scene/1: glTF 2.0 (mesh testa, UV, texture) + scene.json (camere con intrinseci ed
   estrinseci, luci/mappa d'ambiente, materiali con parametri fisici: capelli = eumelanina,
   feomelanina, rugosità longitudinale e azimutale, IOR 1.55, inclinazione cuticola; pelle = albedo,
   raggi SSS, rugosità) + file binario delle curve del groom (raggio per nodo, UV della radice,
   seme per follicolo). JSON Schema unico, validatori in TS e Python, test di round-trip.
3. Web: esportazione della scena (flag di sviluppo + comando Playwright) dagli stessi dati usati
   per il render, senza ricalcoli divergenti.
4. engine/ (Python 3.11, uv, versioni esatte di bpy e mitsuba): comando
   `uv run engine render <scena> --camera <nome> --spp <n> --seed <s>` con Cycles su GPU
   (OptiX/CUDA, fallback CPU), Principled Hair BSDF (modello Chiang), Principled BSDF con SSS
   random walk, uscita EXR lineare + PNG sRGB, denoise OIDN opzionale (le metriche usano anche il
   non denoised), esecuzione deterministica.
5. Test: white furnace sul materiale capelli (conservazione dell'energia), sfera analitica,
   round-trip del formato, render della scena demo con tempi registrati.

GATE: gate comune; per ogni camera della scena demo l'IoU tra sagoma web e sagoma Cycles ≥ 0,99
(dimostra che formato e convenzioni coincidono); tempi di render documentati su RTX 3060.
```

## Prompt 4 — Camere e geometria della testa accurate

```
Esegui il Prompt 4 di docs/PIANO-10-PROMPT.md (leggi prima la sezione 0).

OBIETTIVO: pose delle camere e forma della testa ricostruite con errore misurato in pixel e in mm,
e ogni vertice sa se è osservato o stimato.

1. Intrinseci: da ChArUco se presente, altrimenti da EXIF (focale equivalente) con incertezza
   dichiarata; distorsione radiale se stimabile. Niente proiezione ortografica implicita.
2. Pose per vista via PnP sui landmark, poi ottimizzazione congiunta multi-vista (tipo bundle
   adjustment) di pose e forma: riproiezione dei landmark + sagome di tutte le viste di costruzione
   + regolarizzazione del cranio parametrico. Implementazione TS in worker (gira online).
3. Scala metrica dalla tavola ChArUco; senza tavola, stima dal diametro dell'iride marcata come
   STIMATA con il suo intervallo.
4. Mappa di confidenza per vertice (osservato ≥2 viste / 1 vista / stimato), salvata nella scena.
   Orecchie e collo trattati esplicitamente.
5. Ground truth sintetica con il motore locale: una testa nota renderizzata da Cycles con camere
   note → ricostruzione → errore in mm (Chamfer medio, HD95) e errore di posa. Test di regressione.

GATE: gate comune; su viste di validazione reali IoU sagoma ed errore landmark migliorano rispetto
alla baseline (riporta il rapporto con la soglia di rumore); nessuna regressione sul crop del volto.
```

## Prompt 5 — Pelle, luce e colore fedeli

```
Esegui il Prompt 5 di docs/PIANO-10-PROMPT.md (leggi prima la sezione 0).

OBIETTIVO: colore della pelle e illuminazione separati correttamente, così il volto resta fedele
sotto qualsiasi angolazione e il taglio si può renderizzare con la luce della foto originale.

1. Pipeline colore lineare: inversa sRGB, bilanciamento del bianco dal cartoncino, gestione EXIF;
   nessuna correzione nascosta.
2. Stima della luce per foto e albedo "de-illuminata": riferimento con Mitsuba 3 (rendering
   differenziabile) nel motore locale; implementazione browser veloce (armoniche sferiche di ordine
   2–3 stimate ai minimi quadrati sulle normali ricostruite) validata contro Mitsuba.
3. Texture del volto fusa da più viste con pesi per visibilità e angolo, cuciture senza bordi
   (blending multibanda), 2K–4K; occhi trattati a parte (riflesso corneale).
4. Materiale pelle: raggi SSS e rugosità da letteratura, marcati come parametri stimati.
5. Ground truth sintetica: albedo e luce noti renderizzati in Cycles → recupero → errore ΔE.

GATE: gate comune; ΔE2000 e LPIPS della pelle sulle viste di validazione migliorano; differenza
tra stima browser e stima Mitsuba documentata e sotto una soglia scritta nell'ADR.
```

## Prompt 6 — Analisi dei capelli dalle foto

```
Esegui il Prompt 6 di docs/PIANO-10-PROMPT.md (leggi prima la sezione 0).

OBIETTIVO: dalle foto si ricavano, con errore misurato, maschera fine dei capelli, attaccatura,
direzione delle ciocche, colore fisico (melanina), spessore e tipo di riccio.

1. Matting dei capelli con alpha fine ai bordi delle ciocche, migliore del segmentatore attuale:
   confronta almeno due approcci (es. raffinamento guidato del segmentatore vs modello di matting
   con licenza permissiva via ONNX Runtime Web), scegli con i numeri (ADR).
2. Attaccatura e riga attuale; campi di orientamento 2D multiscala (banco di Gabor) con confidenza.
3. Colore → eumelanina/feomelanina: LUT precalcolata dal motore locale (Chiang) consultata nel
   browser; verifica su render sintetici con melanina nota.
4. Spessore del fusto e densità dalla foto della ciocca (hairScan esistente) con incertezza.
5. Tipo 1A–4C: insieme etichettato (chiedimi le etichette o i campioni se mancano), matrice di
   confusione, probabilità calibrate, astensione quando l'incertezza è alta.

GATE: gate comune; F-score di bordo del matting su ≥ 20 immagini annotate a mano; errore di
melanina su sintetico; matrice di confusione del tipo pubblicata in docs/validation.
```

## Prompt 7 — Groom: capelli attuali e taglio Middle Part fisicamente coerente

```
Esegui il Prompt 7 di docs/PIANO-10-PROMPT.md (leggi prima la sezione 0).

OBIETTIVO: (a) i capelli attuali ricostruiti in 3D somigliano alle foto da ogni vista;
(b) il Middle Part con taper si ottiene tagliando e acconciando QUEI capelli, in modo fisicamente
possibile.

1. Capelli attuali: volume dai matting di tutte le viste (visual hull), campo di orientamento 3D
   sollevato dai campi 2D multi-vista, fibre cresciute dalle radici sul cuoio capelluto lungo il
   campo, riccio dal tipo, ciocche (clumping) e fibre ribelli; le zone non viste sono STIMATE.
2. Taglio: lunghezze per zona con parametri da barbiere (guardia in mm, altezza d'inizio del taper,
   sfumatura), riga scelta dall'utente; assestamento fisico in worker (dinamica a posizione o
   aste di Cosserat semplificate: gravità, collisione col cuoio capelluto, coesione tra ciocche).
3. Vincoli di realtà: il taglio può solo accorciare; se lo stile richiede capelli più lunghi di
   quelli presenti, l'app lo segnala invece di inventarli. Nessuna compenetrazione col cranio.
4. Determinismo: stessi input → stesso groom (semi per follicolo), anteprima e HD coerenti.
5. Validazione reale: se possibile, coppie prima/dopo di volontari che fanno davvero il taglio;
   se non disponibili, il "dopo" resta dichiarato NON VALIDATO in STATUS.

GATE: gate comune; per (a) IoU sagoma ed errore di orientamento sulle viste di validazione
migliorano; per (b) test di lunghezza, collisione e determinismo verdi; prestazioni nei budget
dei profili esistenti.
```

## Prompt 8 — Render fotorealistico locale e "foto dopo"

```
Esegui il Prompt 8 di docs/PIANO-10-PROMPT.md (leggi prima la sezione 0).

OBIETTIVO: il motore locale produce immagini dei capelli attuali indistinguibili dalle foto di
validazione e, con la stessa scena, la foto "dopo" del taglio nella luce e nella camera originali.

1. Fit dei parametri del materiale capelli (melanina dal prompt 6, rugosità, cuticola) per ricerca
   su griglia o ottimizzazione bayesiana con LPIPS/ΔE sulla regione capelli; luce dal prompt 5,
   camere dal prompt 4.
2. Render dei capelli attuali alle viste di validazione → benchmark (è la misura principale del
   realismo).
3. Foto "dopo": render nella camera e luce della foto originale, composito solo su capelli e
   cuoio capelluto con matting corretto e ombre portate su pelle e collo (shadow catcher);
   sfondo, vestiti e volto restano i pixel originali.
4. Test percettivo cieco: coppie foto reale / render dei capelli attuali alla stessa vista,
   N valutatori; obiettivo ≈ 50% di riconoscimento corretto. Protocollo e risultati in
   docs/validation (prepara il test, i valutatori li organizzo io).

GATE: gate comune; rapporto con la soglia di rumore per regione riportato; volto e sfondo del
composito identici pixel per pixel all'originale fuori dalla maschera.
```

## Prompt 9 — Conversione per il web

```
Esegui il Prompt 9 di docs/PIANO-10-PROMPT.md (leggi prima la sezione 0).

OBIETTIVO: il motore del browser riproduce il riferimento locale entro soglie misurate, sui
dispositivi target, con gli stessi input.

1. Shading capelli: sostituire l'approssimazione a tre lobi con un modello tipo Chiang/d'Eon basato
   su LUT generate dal motore locale (scattering azimutale per melanina e rugosità) + scattering
   multiplo approssimato (dual scattering); mantenere le mappe d'opacità esistenti.
2. Pelle: SSS pre-integrato o in spazio schermo con i raggi del prompt 5; luce SH del prompt 5;
   tone mapping identico al motore locale tramite LUT 3D esportata.
3. Asset: texture KTX2/Basis, mesh meshopt, curve quantizzate; i profili/LOD esistenti restano
   con budget di memoria e fps documentati.
4. Test di parità: per ogni scena della suite, render web vs Cycles alla stessa camera con soglie
   LPIPS/ΔE per regione; in CI con SwiftShader a risoluzione ridotta, in locale su GPU.
5. WebGPU solo se le misure mostrano un guadagno reale; WebGL 2 resta il fallback.
6. ADR: serve un render HD su server GPU? Decidi con i numeri di parità e una stima dei costi;
   NON implementarlo senza il mio ok.

GATE: gate comune; parità entro soglia su tutte le scene; tempi e memoria per profilo nel report;
nessuna richiesta verso origini esterne.
```

## Prompt 10 — Pubblicazione online

```
Esegui il Prompt 10 di docs/PIANO-10-PROMPT.md (leggi prima la sezione 0). Per le modifiche
all'interfaccia applica la skill web-design-antislop.

OBIETTIVO: Parted è pronto per essere pubblicato come sito, sicuro, rispettoso della privacy,
con qualità verificata automaticamente a ogni rilascio.

1. ADR hosting: confronta almeno due opzioni (es. Cloudflare Pages, Netlify, GitHub Pages,
   container con Caddy) su costo, header configurabili, limiti di dimensione per modelli/WASM.
2. Header: CSP stretta (con wasm-unsafe-eval solo se richiesto da MediaPipe), HSTS, COOP/COEP se
   servono i thread WASM, cache immutabile per asset con hash, Dockerfile statico se si sceglie
   il container.
3. Privacy e legale: elaborazione solo sul dispositivo, nessuna analytics con dati personali,
   informativa privacy (dati biometrici), consenso prima del caricamento foto, pagina licenze
   (MediaPipe Apache-2.0, modelli, font OFL), avviso sulle zone stimate con overlay d'incertezza.
4. Qualità: WCAG 2.2 AA, matrice browser/dispositivi (Chrome, Edge, Firefox, Safari iOS, Android
   di fascia bassa), gestione errori WebGL/memoria, SEO e anteprime social.
5. CI/CD: build, unit, e2e, parità, benchmark come gate; anteprime di deploy; monitoraggio errori
   senza dati personali.
6. Report finale di rilascio in docs/validation/RELEASE.md: tutte le metriche, cosa è validato,
   cosa è stimato, limiti noti.
7. FERMATI prima del deploy: mostrami cosa verrà pubblicato, dove e con quale account, e attendi
   il mio ok. Il deploy e il dominio li confermo io.

GATE: gate comune; audit Lighthouse e accessibilità senza errori bloccanti; pipeline CI verde
sul branch; checklist di pre-lancio completata.
```

---

## Dipendenze tra i prompt
```
1 ─► 2 ─► 3 ─► 4 ─► 5 ─┬─► 7 ─► 8 ─► 9 ─► 10
                  └─► 6 ─┘
```
I prompt 5 e 6 possono procedere in parallelo dopo il 4 (file diversi); il 7 richiede entrambi.

## Cosa serve dall'utente durante il percorso
- Prompt 2: foto di almeno 1 soggetto secondo il protocollo (≥ 5 soggetti per dichiarare "validato"),
  tavola ChArUco stampata, consenso.
- Prompt 6: etichette o campioni per i tipi di capello.
- Prompt 7–8: se possibile, volontari prima/dopo un vero taglio e valutatori per il test cieco.
- Prompt 9–10: ok su eventuale server GPU, scelta hosting, account e dominio.
