# ADR 0001 — Motore ibrido: riferimento locale (Cycles) + motore web calibrato

Stato: Accepted · Data: 2026-11-23

## Contesto

- Parted ricostruisce testa 3D e capelli da foto e li mostra nel browser (Three.js, WebGL 2, fibre
  disegnate come ribbon con shader dedicato). Il sito sarà statico e online.
- L'obiettivo "accuratezza misurata" (docs/PIANO-10-PROMPT.md, sezione 0) richiede un riferimento
  fotorealistico indipendente dal motore web, con ground truth nota per i test e per calibrare il
  motore web (LUT, parametri).
- Il render web gira sul dispositivo dell'utente: non può usare un path tracer completo. Un path
  tracer completo (Cycles, Principled Hair BSDF Chiang) esiste già, validato e gratuito.
- Hardware di sviluppo: Windows 10, NVIDIA RTX 3060 (OptiX/CUDA). Misurato: scena demo
  (98.000 fili, 893x1500, 256 spp) 6-9 s per camera su OptiX, ~60 s su CPU (Ryzen 7 5700G).
- Licenze: il modulo `bpy` (Blender come libreria Python) è GPL-3.0.

## Alternative considerate

1. **Solo browser.** Nessun riferimento: ogni calibrazione sarebbe un confronto del motore con se
   stesso, nessuna scena sintetica con verità nota, nessuna misura di energia (white furnace).
   Scartata.
2. **Render su server GPU per ogni utente.** Costo per richiesta, dati biometrici (GDPR art. 9) che
   lasciano il dispositivo, operatività. Resta una decisione separata (Prompt 9), da prendere solo
   con i numeri e con l'ok dell'utente.
3. **Solo Mitsuba 3.** Ottimo per il rendering differenziabile, ma modello dei capelli e strumenti
   di import (glTF, curve) meno maturi di Blender; Cycles fornisce subito il Principled Hair BSDF e
   il denoiser OIDN.

## Decisione

Architettura ibrida:

- `engine/` (Python 3.13, uv, `bpy` 5.3.0 con versioni esatte) è il **riferimento locale**: valida e
  path-traccia scene `parted-scene/1` con Cycles (OptiX/CUDA, fallback CPU, deterministico).
- Il **motore web** resta l'unico percorso online, **calibrato** sul riferimento tramite LUT e
  parametri e verificato con un test di parità (`parted-engine parity`: IoU e F-score delle sagome).
- Mitsuba 3 è **rimandato al Prompt 5** (stima inversa di luce e albedo); non è una dipendenza ora.
- Il motore locale non è distribuito con il sito: la GPL di `bpy` non si propaga al codice web
  statico. Se il motore locale venisse mai distribuito, la licenza va rivalutata (GPL-3.0).

## Conseguenze

- Il formato di scena (ADR 0002) è il contratto tra i due motori.
- Il riferimento usa un modello pelle temporaneo (`photo_emission`) e luci mappate in modo
  approssimato: la parità fotometrica non è garantita in versione 1, la parità di geometria
  (sagoma) sì.
- `bpy` è un pacchetto da ~350 MB legato a una versione esatta di Python (3.13 per bpy 5.3.0).
- Ogni capacità calcolata per utente online deve avere un'implementazione nel browser.
