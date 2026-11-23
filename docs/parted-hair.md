# Parted · Motore locale dei capelli

## Ingresso e ricostruzione

Lo studio React/Vite in `apps/web/src/parted` usa Three.js e WebGL 2. MediaPipe Tasks
legge landmark, segmenti del volto e contorni da una foto frontale e due profili.
Il WASM, i modelli e la topologia sono risorse del sito locale. `head.ts` combina i
landmark frontali, le silhouette laterali e un cranio parametrico, quindi proietta le
tre foto sulle superfici. La stessa testa produce tutte le angolazioni.

Il motore **Originale** usa una calotta opaca con trama dipinta, fasce geometriche
larghe con un atlante alpha e linee sovrapposte. Lo shader applicava anche una
fascia sfumata ai lati del cranio. L'orientamento della trama e i riflessi
del materiale standard seguivano la superficie delle fasce, creando creste
piatte e bande triangolari visibili soprattutto sui lati e sulla nuca.

## Fibre 3D

- `groomSurface.ts` campiona il cranio ricostruito con raggi e confronta il bordo
  previsto con il passaggio capelli-pelle della maschera frontale. Il colore
  del groom combina i campioni segmentati delle viste con copertura sufficiente.
- `groom.ts` e `groom.worker.ts` generano curve con raggio variabile, radici ancorate
  e punte affusolate. La riga cambia larghezza lungo il cranio e una fascia di fibre
  corte raccorda le tempie alla corona e alla nuca. Dopo la radice, le curve
  seguono un profilo del cranio filtrato e vengono rialzate gradualmente dove
  incontrano la superficie campionata. I semi per follicolo fanno coincidere
  le fibre condivise da anteprima e HD.
- `fibreGroom.ts` trasferisce sulla GPU nodi di controllo e raggi in una texture dati.
  Un'unica geometria istanziata interpola le curve e proietta la sezione di ogni
  fibra. In anteprima, un campionamento stabile per fibra conserva la copertura
  dei fusti sottili quando molti strati ricadono nello stesso pixel. Sulle GPU
  discrete l'anteprima usa almeno 1,5 pixel di rendering per pixel CSS.
- `fibreMaterial.ts` ricostruisce la sezione cilindrica nello shader. Tre lobi
  approssimano riflessione anisotropa, trasmissione e riflessione interna. La
  larghezza della sorgente e il percorso ottico dentro il fusto determinano
  intensità e contrasto dei riflessi. Una mappa a quattro strati accumula
  l'opacità ottica verso la luce principale e oscura fibre e cuoio capelluto.
  La proiezione fotografica e la geometria del volto restano condivise.
- `renderPortrait.ts` mantiene la posa e rende il PNG in blocchi. Nel profilo
  alto combina supersampling 2×, fino a 4 campioni MSAA e un resolve in spazio
  lineare. La soglia dei blocchi rispetta i limiti WebGL del dispositivo.

## Risorse e livelli di dettaglio

| Profilo WebGL | Fibre in anteprima | Fibre in HD | PNG HD |
| --- | ---: | ---: | ---: |
| GPU discreta compatibile | 36.000 | 98.000 | 2400 × 3000 |
| Profilo intermedio | 20.000 | 62.000 | 2400 × 3000 |
| Software o risorse ridotte | 12.000 | 32.000 | 1440 × 1800 |
| Secondo tentativo a memoria ridotta | — | 20.000 | 1200 × 1500 |

La selezione usa il renderer WebGL, i limiti di texture e campionamento e, quando
disponibile, l'indicazione di memoria del browser. WebGL non espone la VRAM
libera. Il buffer del groom da 98.000 fibre occupa circa 23,5 MB, esclusi il
framebuffer, le foto e le strutture del driver. Il browser riusa cranio, groom
attivo e atlante d'ombra durante l'orbita. Il buffer HD dell'ultimo profilo
viene riusato tra esportazioni e scartato al cambio del profilo. Il lavoro CPU
va al worker. Se il worker è indisponibile, la generazione avanza a blocchi.

## Verifica riproducibile

Avvia dalla radice del repository con PowerShell e dipendenze già installate.

```powershell
npm --prefix apps/web run build
npm --prefix apps/web run preview -- --host 127.0.0.1 --port 4173 --strictPort
```

In un altro terminale:

```powershell
npm --prefix apps/web test -- --run
$env:PARTED_CAPTURE='1'
node tests/e2e/parted.js
```

Playwright esporta fronte, profili e retro dei due motori in
`test-results/parted` con le stesse tre foto demo incluse nel repository.
Controlla anche caricamento, errore e ripristino, cambio profilo, mobile,
annullamento e assenza di richieste verso origini esterne. La variabile
`PARTED_SOFTWARE=1` prova il profilo software di Chromium.

### Risultato del confronto

La build di produzione è stata provata con Chrome su RTX 3060. Le otto
esportazioni hanno risoluzione 2400 × 3000. Per il motore a fibre i PNG
hanno richiesto circa 1,4–2,6 secondi l'uno, generazione e salvataggio compresi.
Su SwiftShader è stato esportato un PNG da 1440 × 1800. Il test ha bloccato
le origini esterne durante l'intero flusso e non ha osservato tentativi verso di esse.

| Zona | Osservazione dai PNG HD |
| --- | --- |
| Fronte e riga | La riga varia larghezza e la pelle esposta in alto diminuisce. I fusti corti si distinguono lungo il bordo della fronte. |
| Profili e densità | Una fascia di fusti più corti raccorda il taper alla massa. La porzione rada vicino alle orecchie resta visibile. |
| Nuca | Le fibre seguono la curva della testa. Scompaiono i bordi triangolari e la trama ripetuta della calotta precedente. |
| Luce e materiale | I riflessi sono più leggibili nelle zone esposte, soprattutto su corona e retro. |
| Volto e coerenza | Tutte le viste usano un unico modello. Il crop frontale da 420 × 1430 pixel su naso, bocca e mento è identico tra originale e le due versioni a fibre. |

## Limiti

Il confronto riguarda il set demo sintetico. L'attaccatura posteriore, la
parte alta del cranio e la geometria dei capelli coperti restano stime.
L'esatta forma del cuoio capelluto e la densità follicolare individuale
richiederebbero dati aggiuntivi. Lo shader approssima lo scattering e la
trasmissione per mantenere una vista interattiva. La separazione della riga
può apparire ancora regolare e i lati dipendono dalla qualità delle sagome.

La soluzione integrata mantiene il confronto sulla stessa scena e opera
sulle risorse WebGL 2 già necessarie al sito. WebGPU e un processo Blender
avrebbero aggiunto altri requisiti di esecuzione. Un modello generativo
locale di refinement richiederebbe una verifica separata dell'identità e
della coerenza delle viste. Il risultato qui verificato è quello del
renderer geometrico locale.
