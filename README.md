# Parted

Parted ricostruisce una testa 3D da una foto frontale e due profili per provare il Middle Part con taper.
Il browser elabora le immagini sul dispositivo e mostra un modello ruotabile a 360° con zoom animato.
La sezione **Analisi capelli** suggerisce un tipo da 1A a 4C a partire da una foto di una ciocca isolata.
Tipo e spessore del fusto modificano la geometria del taglio.

## Esecuzione in locale

```powershell
cd apps/web
npm ci
npm run build
npm run preview -- --host 127.0.0.1 --port 4173 --strictPort
```

Apri [Parted in locale](http://127.0.0.1:4173) e scegli **Usa foto demo** oppure carica i tre scatti.
Servono Node.js compatibile con Vite e un browser con WebGL 2.

## Test

Dalla radice del repository, con PowerShell e dipendenze già installate. Serve la preview attiva su 127.0.0.1:4173.

```powershell
npm --prefix apps/web run typecheck
npm --prefix apps/web test -- --run          # test unitari (vitest)
npm install --prefix tests/e2e --no-package-lock
node tests/e2e/parted.js                     # test nel browser (Playwright)
$env:PARTED_CAPTURE='1'; node tests/e2e/parted.js   # esporta anche i PNG in test-results/parted
```

I dettagli della verifica sono in [docs/parted-hair.md](docs/parted-hair.md).

## Limiti

La demo include tre immagini sintetiche della stessa persona. La forma del cranio e le aree occluse vengono
stimate. La fedeltà geometrica e la classificazione automatica dei capelli non sono validate su persone e campioni reali.

## Documenti

- [docs/parted-hair.md](docs/parted-hair.md): motore dei capelli e verifica riproducibile
- [docs/STATUS.md](docs/STATUS.md): stato reale delle funzioni
- [docs/PIANO-10-PROMPT.md](docs/PIANO-10-PROMPT.md): piano verso il fotorealismo misurato
- [docs/AVANZAMENTO.md](docs/AVANZAMENTO.md): avanzamento del piano

Il codice del precedente Facial Digital Twin è archiviato nel tag git `archive/fdt-final`.
