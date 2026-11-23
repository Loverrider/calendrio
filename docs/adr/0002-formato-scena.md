# ADR 0002 — Formato di scena `parted-scene/1`

Stato: Accepted · Data: 2026-11-23

## Contesto

- Web (scrive) e motore locale (legge) devono vedere la stessa scena: stessa geometria, camere,
  colori e capelli, senza ricalcoli divergenti.
- La testa è un insieme di mesh con UV e texture cotte; i capelli sono ~98.000 fili da 15 punti di
  controllo (1,47 M punti nella scena demo), valutati nel browser come spline Catmull-Rom uniformi.
- Servono hash dei file, schema validabile (TS e Python) e convenzioni esplicite (assi, camere, colore).

## Alternative considerate

1. **USD (OpenUSD).** Modello ricco (curve, materiali) ma toolchain pesante in TS/browser e in
   Python; import in Blender e Cycles meno diretto del glTF.
2. **Alembic per le curve.** Standard per i capelli nei DCC, ma binario complesso, nessun lettore
   leggero in TS, nessun vantaggio di dimensione rispetto al nostro layout.
3. **glTF completo con estensioni custom** (curve, materiali capelli). Un file solo, ma le estensioni
   non standard non sono lette dagli importatori e non esiste una rappresentazione standard dei fili.

## Decisione

`parted-scene/1` è una directory: **glTF 2.0** (`geometry.glb`, mesh pelle) + **`scene.json`**
(validato da `schema/parted-scene-1.schema.json`; camere, luci, materiali, elenco file con sha256) +
**`groom.bin`** (curve, layout in `schema/README.md`) + texture `skin_<nodo>.png` + `reference_web/`
opzionale. Convenzioni (dettaglio in `schema/README.md`):

- Destrorso, +Y in alto, il volto guarda +Z. Il motore converte in Blender con `(x,y,z) -> (x,-z,y)`.
- Camere prospettiche con look-at, fov verticale, pixel quadrati.
- Colore: texture sRGB, colori dei materiali in scena in Rec.709 lineare; uscita `srgb-standard`
  (OETF sRGB senza curva tonale).
- Capelli: i punti di `groom.bin` sono punti di controllo Catmull-Rom (tensione 0,5, punti fantasma
  riflessi); il motore li tessella come lo shader web (32 segmenti per filo, 21 con profilo `low`).
- **La pelle `photo_emission` è un modello esplicito e temporaneo**: la texture cotta è il colore
  proiettato dalla foto (illuminazione della foto inclusa) ed è resa come emissione, così i due
  motori mostrano gli stessi colori. Un modello fisico con albedo arriva con il Prompt 5.

## Conseguenze

- Un solo schema JSON valida la scena; hash e controllo dei percorsi (niente assoluti, niente `..`).
- Il formato è versionato (`parted-scene/1`): modifiche incompatibili richiedono una nuova versione.
- Le luci sono valori three.js; il motore le mappa in modo approssimato (vedi `engine/README.md`).
- glTF fa da ponte con strumenti standard (Blender, viewer); le curve restano in un binario semplice.
