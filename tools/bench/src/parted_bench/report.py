"""Aggregate every <out>/subjects/*.json into report.json and report.md."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np

from .common import write_json
from .keys import GROUP_ORDER, HIGHER_IS_BETTER, INFO_KEYS, REGION_ORDER

REPORT_SCHEMA = "parted-bench-report/1"

GROUP_TITLES = {
    "construction": "Viste di costruzione (adattamento sulle foto di training: NON è una validazione)",
    "validation": "Viste di validazione (foto mai usate per costruire il modello)",
    "noise_floor": "Soglia di rumore (foto frontale vs ri-scatto frontale, nessun render)",
}
REGION_TITLES = {
    "head": "sagoma testa (capelli + pelle viso)",
    "hair": "capelli",
    "face_skin": "pelle del viso",
    "hairline": "attaccatura",
    "landmarks": "landmark del viso",
}


def _stats(values: list[float], metric: str) -> dict[str, float | int]:
    arr = np.asarray(values, dtype=np.float64)
    worst = arr.min() if metric in HIGHER_IS_BETTER else arr.max()
    return {
        "mean": float(arr.mean()),
        "median": float(np.median(arr)),
        "p95": float(np.percentile(arr, 95)),
        "worst": float(worst),
        "n": int(arr.size),
    }


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def load_subject_results(out_dir: Path) -> list[dict[str, Any]]:
    folder = out_dir / "subjects"
    results = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["_file"] = path.name
        results.append(data)
    return results


def load_geometry_results(out_dir: Path) -> list[dict[str, Any]]:
    folder = out_dir / "geometry"
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))] if folder.is_dir() else []


def aggregate(results: list[dict[str, Any]]) -> dict[str, Any]:
    raw: dict[tuple, list[float]] = {}
    ratio_raw: dict[tuple, list[float]] = {}
    for res in results:
        kind = "synthetic" if res["synthetic"] else "real"
        for view in res["views"]:
            for region, entry in view["regions"].items():
                bucket = "comparable" if entry.get("comparable", True) else "not_comparable"
                for key, value in entry.items():
                    if _is_number(value) and key not in INFO_KEYS:
                        raw.setdefault((res["engine"], kind, bucket, view["group"], region, key), []).append(value)
        for region, metrics in res.get("ratio_validation_over_noise_floor", {}).items():
            for key, value in metrics.items():
                if _is_number(value):
                    ratio_raw.setdefault((res["engine"], kind, region, key), []).append(value)

    aggregates: dict[str, Any] = {}
    for (engine, kind, bucket, group, region, key), values in sorted(raw.items()):
        node = aggregates.setdefault(engine, {}).setdefault(kind, {}).setdefault(bucket, {})
        node.setdefault(group, {}).setdefault(region, {})[key] = _stats(values, key)
    ratios: dict[str, Any] = {}
    for (engine, kind, region, key), values in sorted(ratio_raw.items()):
        ratios.setdefault(engine, {}).setdefault(kind, {}).setdefault(region, {})[key] = _stats(values, "ratio")

    return {
        "schema": REPORT_SCHEMA,
        "subjects": [
            {
                "subject_id": r["subject_id"],
                "engine": r["engine"],
                "synthetic": r["synthetic"],
                "render_hair_state": r.get("render_hair_state"),
                "white_balance_applied": r["white_balance"]["applied"],
                "views": sorted({f"{v['group']}:{v['id']}" for v in r["views"]}),
                "file": r["_file"],
            }
            for r in results
        ],
        "aggregates": aggregates,
        "ratio_validation_over_noise_floor": ratios,
    }


def _fmt(value: float) -> str:
    return f"{value:.4g}"


def _table(block: dict[str, Any]) -> list[str]:
    lines = ["| Regione | Metrica | media | mediana | p95 | peggiore | n |", "|---|---|---:|---:|---:|---:|---:|"]
    for region in [r for r in REGION_ORDER if r in block]:
        for key, s in block[region].items():
            lines.append(
                f"| {REGION_TITLES[region]} | `{key}` | {_fmt(s['mean'])} | {_fmt(s['median'])} | "
                f"{_fmt(s['p95'])} | {_fmt(s['worst'])} | {s['n']} |"
            )
    return lines


def _ratio_table(block: dict[str, Any]) -> list[str]:
    lines = ["| Regione | Metrica | media | mediana | p95 | peggiore | n soggetti |", "|---|---|---:|---:|---:|---:|---:|"]
    for region in [r for r in REGION_ORDER if r in block]:
        for key, s in block[region].items():
            lines.append(
                f"| {REGION_TITLES[region]} | `{key}` | {_fmt(s['mean'])} | {_fmt(s['median'])} | "
                f"{_fmt(s['p95'])} | {_fmt(s['worst'])} | {s['n']} |"
            )
    return lines


EXPLANATION = """\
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
"""


def render_markdown(report: dict[str, Any], generated_at: str) -> str:
    out = [
        "# Parted — report di validazione",
        "",
        f"Generato: {generated_at} (UTC). I numeri non dipendono dalla data: rieseguire il benchmark sugli stessi input",
        "produce JSON identici (`docs/validation/subjects/*.json`).",
        "",
        "## Soggetti inclusi",
        "",
        "| Soggetto | Tipo | Motore | Stato capelli del render | Bilanciamento bianco | Viste |",
        "|---|---|---|---|---|---|",
    ]
    for s in report["subjects"]:
        kind = "**SINTETICO**" if s["synthetic"] else "reale"
        out.append(
            f"| `{s['subject_id']}` | {kind} | {s['engine']} | {s['render_hair_state']} | "
            f"{'sì' if s['white_balance_applied'] else 'no'} | {', '.join(s['views'])} |"
        )
    if not any(not s["synthetic"] for s in report["subjects"]):
        out += ["", "> **Nessun soggetto reale misurato**: i numeri sotto riguardano solo il demo SINTETICO e",
                "> non sono una misura di accuratezza su volti reali."]

    for engine, kinds in report["aggregates"].items():
        for kind in ("real", "synthetic"):
            if kind not in kinds:
                continue
            label = "SINTETICO (demo, non misura su volti reali)" if kind == "synthetic" else "reali"
            out += ["", f"## Motore `{engine}` — soggetti {label}"]
            block = kinds[kind].get("comparable", {})
            for group in GROUP_ORDER:
                if group in block:
                    out += ["", f"### {GROUP_TITLES[group]}", ""] + _table(block[group])
            ratios = report["ratio_validation_over_noise_floor"].get(engine, {}).get(kind)
            if ratios:
                out += ["", "### Rapporto validazione / soglia di rumore (1,0 = indistinguibile da un secondo scatto)", ""]
                out += _ratio_table(ratios)
            elif "validation" not in block:
                out += ["", "_Nessuna vista di validazione: nessun rapporto con la soglia di rumore._"]
            not_comparable = kinds[kind].get("not_comparable")
            if not_comparable:
                out += [
                    "",
                    "### NON CONFRONTABILI — il render mostra il taglio di destinazione, non i capelli attuali",
                    "",
                    "Queste righe sono escluse da medie e rapporti sopra; sono riportate solo per trasparenza.",
                ]
                for group in GROUP_ORDER:
                    if group in not_comparable:
                        out += ["", f"#### {GROUP_TITLES[group]}", ""] + _table(not_comparable[group])
    out += ["", EXPLANATION]
    return "\n".join(out)


def geometry_summary(geo: dict[str, Any]) -> dict[str, Any]:
    aligned = list(geo["cameras"]["aligned"].values())
    absolute = list(geo["cameras"]["absolute"].values())

    def worst(items: list[dict[str, Any]], key: str, absolute_value: bool = False) -> float | None:
        values = [c[key] for c in items if isinstance(c.get(key), (int, float))]
        if absolute_value:
            values = [abs(v) for v in values]
        return max(values) if values else None

    shape = geo["shape"]
    keys = ("chamfer_mm", "hd95_mm")
    return {
        "subject_id": geo["subject_id"],
        "label": geo["label"],
        "absolute": {r: {k: shape["absolute"][r][k] for k in keys} for r in ("whole", "face")},
        "aligned": {r: {k: shape["aligned"][r][k] for k in keys} for r in ("whole", "face")},
        "alignment_scale": shape["alignment"]["scale"],
        "rotation_error_deg_max": worst(aligned, "rotation_error_deg"),
        "rotation_error_deg_max_absolute": worst(absolute, "rotation_error_deg"),
        "position_error_pct_max": worst(aligned, "position_error_pct_of_distance"),
        "focal_error_abs_pct_max": worst(aligned, "focal_error_pct", absolute_value=True),
        "scale_error_pct_raw": geo["scale"]["raw_error_pct"],
        "scale_error_pct_physical": geo["scale"]["physical_error_pct"],
    }


GEOMETRY_EXPLANATION = """\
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
"""


def _geometry_markdown(summaries: list[dict[str, Any]]) -> list[str]:
    def f(value: Any) -> str:
        return "n/d" if value is None else _fmt(value)

    out = ["", "## Geometria — verità SINTETICA (non è una misura su volti reali)", "", GEOMETRY_EXPLANATION]
    out += [
        (
            "| Soggetto | Ricostruzione | Testa assoluto Chamfer / HD95 (mm) | Testa allineato Chamfer / HD95 (mm) | "
            "Viso allineato Chamfer / HD95 (mm) | Rotazione max (°) ass. / all. | Posizione max (%) | "
            "Focale max (%) | Scala raw / fisica (%) |"
        ),
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in summaries:
        a, b, fa = s["absolute"]["whole"], s["aligned"]["whole"], s["aligned"]["face"]
        out.append(
            f"| `{s['subject_id']}` **SINTETICO** | `{s['label']}` | {f(a['chamfer_mm'])} / {f(a['hd95_mm'])} | "
            f"{f(b['chamfer_mm'])} / {f(b['hd95_mm'])} | {f(fa['chamfer_mm'])} / {f(fa['hd95_mm'])} | "
            f"{f(s['rotation_error_deg_max_absolute'])} / {f(s['rotation_error_deg_max'])} | "
            f"{f(s['position_error_pct_max'])} | {f(s['focal_error_abs_pct_max'])} | "
            f"{f(s['scale_error_pct_raw'])} / {f(s['scale_error_pct_physical'])} |"
        )
    return out


def regenerate(out_dir: Path) -> tuple[Path, Path]:
    results = load_subject_results(out_dir)
    report = aggregate(results)
    geometry = [geometry_summary(g) for g in load_geometry_results(out_dir)]
    if geometry:
        report["geometry_synthetic"] = geometry
    write_json(out_dir / "report.json", report)
    generated_at = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M")
    md_path = out_dir / "report.md"
    markdown = render_markdown(report, generated_at)
    if geometry:  # synthetic geometry section goes before the metric explanations
        marker = "## Come leggere le metriche"
        head, sep, tail = markdown.partition(marker)
        markdown = "\n".join([head.rstrip("\n"), *_geometry_markdown(geometry), "", sep + tail])
    md_path.write_text(markdown, encoding="utf-8", newline="\n")
    return md_path, out_dir / "report.json"
