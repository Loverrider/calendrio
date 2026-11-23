# Baseline dei render di Parted

Render congelati prima della pulizia del repository (rimozione del prototipo Facial Digital Twin). Servono come riferimento per verificare che i prossimi interventi non alterino l'aspetto.

- Commit snapshot: `98a6668` (tag `archive/fdt-final`)
- Data: 2026-11-23
- Origine: `PARTED_CAPTURE=1 node tests/e2e/parted.js` contro `vite preview` (build di produzione) su 127.0.0.1:4173, viewport 1440x960
- Renderer WebGL: `ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002504) Direct3D11 vs_5_0 ps_5_0, D3D11)`, MSAA 4 campioni
- Dati: set demo sintetico (tre foto sintetiche); nessuna persona reale
- Formato: gli originali sono PNG HD 2400x3000; qui sono ridotti a 800x1000 e salvati in WebP (qualita 88), circa 0,4 MB in totale

| File | Cosa mostra |
|---|---|
| `fibres-front.webp` | Motore "Fibre 3D" (engine `fibres`), vista frontale |
| `fibres-right.webp` | Motore "Fibre 3D" (engine `fibres`), profilo destro |
| `fibres-left.webp` | Motore "Fibre 3D" (engine `fibres`), profilo sinistro |
| `fibres-back.webp` | Motore "Fibre 3D" (engine `fibres`), vista posteriore |
| `legacy-front.webp` | Motore "Originale" (engine `legacy`), vista frontale |
| `legacy-right.webp` | Motore "Originale", profilo destro |
| `legacy-left.webp` | Motore "Originale", profilo sinistro |
| `legacy-back.webp` | Motore "Originale", vista posteriore |

I tempi di render rilevati dall'e2e erano circa 1,3-2,6 s per immagine HD.
