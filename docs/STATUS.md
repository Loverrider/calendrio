# Stato di Parted

Parted è un prototipo di ricerca. Nessuna funzione è **validata**: non esistono misure su persone reali.
Le demo usano tre foto sintetiche. Stati: `operativo` (funziona ed è coperto dai test sul set demo),
`sperimentale` (funziona ma l'esito è una stima non misurata), `validato` (confrontato con misure indipendenti).

## Funzioni

| Funzione | Stato | Cosa esiste | Cosa manca |
| --- | --- | --- | --- |
| Ingresso foto e landmark MediaPipe | operativo | Foto frontale e due profili, foto demo, errore e ripristino, annullamento; lettura EXIF JPEG locale (`exif.ts`); MediaPipe Tasks locale (478 landmark incl. iridi, segmenti, contorni) senza richieste verso origini esterne (`vision.ts`, `headMask.ts`) | Nessuna misura di robustezza su foto reali variabili (luce, pose, occlusioni); distorsione radiale non stimata nel browser (calibrazione ChArUco offline in `tools/bench`) |
| Ricostruzione della testa | sperimentale | Percorso `v2` predefinito (`?geometry=v1` disponibile): fit congiunto prospettico multi-vista Levenberg–Marquardt in Web Worker (`fitHead.ts`, `pipeline.ts`), retroproiezione prospettica di profilo posteriore, sommità e gola (`silhouette.ts`), scala metrica da iride (`irisScale.ts`, `estimated` ± intervallo 95%), confidenza per vertice `_CONFIDENCE` esportata in glTF (`confidence.ts`); misurato su verità sintetica in `docs/validation/report.md` | Nessun confronto su scansioni 3D o soggetti reali (Prompt 2); su viste di solo profilo il pitch non è osservabile dalla sagoma e resta ancorato al prior del protocollo (stimato); cranio posteriore, orecchie e collo restano stimati dove non osservati |
| Proiezione delle foto | sperimentale | Proiezione prospettica tramite matrici `P = K [R | t]` condivisa tra shader live e bake delle texture (`head.ts`, `sceneExport.ts`) | Nessuna separazione albedo/illuminazione né correzione colore e cuciture multibanda (Prompt 5) |
| Analisi dei capelli 1A–4C | sperimentale | Classificazione da una foto di ciocca isolata (`hairScan.ts`), tabella 1A–4C, tre fasce di spessore, stima da macro di un singolo fusto con esito incerto vicino alle soglie; test unitari | Nessuna validazione su campioni reali; soglie non calibrate; modificabile a mano |
| Motore Originale | operativo | Calotta con trama dipinta, fasce larghe con atlante alpha, mantenuto per il confronto sulla stessa scena | Bande triangolari e creste visibili su lati e nuca (limite noto, motivo del motore a fibre) |
| Motore a fibre | sperimentale | Curve 3D con raggio variabile, radici ancorate, GPU istanziate, shader con tre lobi, ombra a quattro strati (`groom.ts`, `fibreGroom.ts`, `fibreMaterial.ts`); test unitari del groom | Scattering e trasmissione approssimati; riga troppo regolare; densità follicolare e capelli coperti non misurati |
| Export PNG HD | operativo | `renderPortrait.ts` rende a blocchi fino a 2400 × 3000 con supersampling e MSAA; provato con Chrome su RTX 3060 e su SwiftShader (1440 × 1800); e2e Playwright | Provato solo su pochi dispositivi; nessun confronto con foto reali |
| Profili dispositivo | operativo | Quattro profili WebGL (discreta, intermedia, software, memoria ridotta) con fibre e risoluzione diverse, descritti in `docs/parted-hair.md` | Selezione euristica: WebGL non espone la VRAM libera; nessuna matrice di GPU e browser |

## Limiti noti

* Le foto demo sono sintetiche: i risultati non dicono nulla sull'accuratezza su persone reali.
* Geometria della testa e classificazione dei capelli non sono validate; il piano per misurarle è in
  [PIANO-10-PROMPT.md](PIANO-10-PROMPT.md).
* Il test e2e verifica caricamento, errori, profili, mobile e assenza di richieste esterne, non la fedeltà visiva.

Il codice del precedente Facial Digital Twin è archiviato nel tag git `archive/fdt-final`.
