"""Silhouette parity between web renders and Cycles renders (masks, IoU, boundary F-score)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

from .scene import Scene

IOU_GATE = 0.99
ALPHA_THRESHOLD = 0.5
BOUNDARY_TOLERANCE = 0.01  # fraction of the image diagonal


def iou(a: np.ndarray, b: np.ndarray) -> float:
    union = int(np.count_nonzero(a | b))
    return 1.0 if union == 0 else int(np.count_nonzero(a & b)) / union


def boundary(mask: np.ndarray) -> np.ndarray:
    """Mask pixels with at least one 4-neighbour outside the mask (image border counts as outside)."""
    p = np.pad(mask, 1, constant_values=False)
    inner = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    return mask & ~inner


def dilate_disk(mask: np.ndarray, radius: float) -> np.ndarray:
    r = math.ceil(radius)
    h, w = mask.shape
    p = np.pad(mask, r, constant_values=False)
    out = np.zeros_like(mask)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy <= radius * radius:
                out |= p[r + dy : r + dy + h, r + dx : r + dx + w]
    return out


def boundary_fscore(pred: np.ndarray, truth: np.ndarray, tolerance_px: float) -> float:
    bp, bt = boundary(pred), boundary(truth)
    np_, nt = int(np.count_nonzero(bp)), int(np.count_nonzero(bt))
    if np_ == 0 and nt == 0:
        return 1.0
    if np_ == 0 or nt == 0:
        return 0.0
    precision = np.count_nonzero(bp & dilate_disk(bt, tolerance_px)) / np_
    recall = np.count_nonzero(bt & dilate_disk(bp, tolerance_px)) / nt
    return 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)


def png_alpha_mask(path: Path) -> np.ndarray:
    a = np.asarray(Image.open(path).convert("RGBA"))[..., 3].astype(np.float32) / 255.0
    return a > ALPHA_THRESHOLD


def diff_image(web: np.ndarray, cycles: np.ndarray) -> Image.Image:
    """White = both, red = web only, green = Cycles only, black = neither."""
    img = np.zeros(web.shape + (3,), dtype=np.uint8)
    img[web & cycles] = (255, 255, 255)
    img[web & ~cycles] = (255, 40, 40)
    img[~web & cycles] = (40, 255, 40)
    return Image.fromarray(img, "RGB")


def _fmt(x: float) -> str:
    return f"{x:.4f}"


def write_markdown(report: dict, path: Path) -> None:
    lines = [
        "# Parita silhouette web / Cycles",
        "",
        f"- Soglia alpha: {ALPHA_THRESHOLD}; tolleranza bordo: {BOUNDARY_TOLERANCE * 100:.0f}% della diagonale.",
        f"- Campioni per pixel: {report['spp']}; dispositivo: {report['device']['kind']}"
        + (f" ({report['device']['name']})" if report["device"]["name"] else "")
        + f"; bpy {report['bpy_version']}.",
        f"- Gate: IoU solo testa >= {IOU_GATE}. Esito: **{'SUPERATO' if report['passed'] else 'NON SUPERATO'}**.",
        "",
        (
            "| Camera | IoU solo testa | IoU con capelli | F-score bordo (testa) | F-score bordo (capelli) "
            "| Tolleranza (px) | Secondi render |"
        ),
        "|---|---|---|---|---|---|---|",
    ]
    for name, c in report["cameras"].items():
        if "error" in c:
            lines.append(f"| {name} | errore: {c['error']} | | | | | |")
            continue
        lines.append(
            f"| {name} | {_fmt(c['iou_head_only'])} | {_fmt(c['iou_with_hair'])} | {_fmt(c['fscore_head_only'])} "
            f"| {_fmt(c['fscore_with_hair'])} | {c['tolerance_px']:.1f} | {c['seconds_render']:.1f} |"
        )
    lines += [
        "",
        (
            "Note: IoU solo testa confronta la sagoma della pelle (capelli nascosti): dimostra che formato e "
            "convenzioni camera coincidono. IoU con capelli e informativo (le fibre web e le curve Cycles "
            "hanno spessori e antialiasing diversi). Le immagini `<camera>.diff.png` mostrano le differenze "
            "(rosso = solo web, verde = solo Cycles)."
        ),
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def run_parity(scene: Scene, out_dir: Path, *, spp: int = 16, device: str = "auto", seed: int = 0) -> dict:
    from . import render as render_mod  # lazy: needs bpy

    out_dir.mkdir(parents=True, exist_ok=True)
    session = render_mod.Session(scene, device=device, seed=seed)
    cameras: dict[str, dict] = {}
    for cam in scene.cameras:
        name = cam["name"]
        web_hair = scene.path(f"reference_web/{name}.png")
        web_bare = scene.path(f"reference_web/{name}.nohair.png")
        if not (web_hair.is_file() and web_bare.is_file()):
            continue
        entry: dict = {}
        cameras[name] = entry
        m_hair_web, m_bare_web = png_alpha_mask(web_hair), png_alpha_mask(web_bare)
        shape = (cam["height"], cam["width"])
        if m_hair_web.shape != shape or m_bare_web.shape != shape:
            entry["error"] = f"reference size {m_bare_web.shape[::-1]} != camera {shape[::-1]}"
            continue
        bare = session.render(name, spp=spp, hair=False)
        full = session.render(name, spp=spp, hair=True)
        m_bare = bare.rgba[..., 3] > ALPHA_THRESHOLD
        m_full = full.rgba[..., 3] > ALPHA_THRESHOLD
        tol = BOUNDARY_TOLERANCE * math.hypot(cam["width"], cam["height"])
        entry.update(
            iou_head_only=iou(m_bare, m_bare_web),
            iou_with_hair=iou(m_full, m_hair_web),
            fscore_head_only=boundary_fscore(m_bare, m_bare_web, tol),
            fscore_with_hair=boundary_fscore(m_full, m_hair_web, tol),
            tolerance_px=tol,
            seconds_render=bare.seconds + full.seconds,
        )
        diff_image(m_bare_web, m_bare).save(out_dir / f"{name}.diff.png")
        diff_image(m_hair_web, m_full).save(out_dir / f"{name}.hair.diff.png")

    ok = bool(cameras) and all(
        "error" not in c and c["iou_head_only"] >= IOU_GATE for c in cameras.values()
    )
    report = {
        "spp": spp,
        "seed": seed,
        "gate_iou_head_only": IOU_GATE,
        "alpha_threshold": ALPHA_THRESHOLD,
        "boundary_tolerance_fraction_of_diagonal": BOUNDARY_TOLERANCE,
        "device": {"kind": session.device.kind, "name": session.device.name},
        "bpy_version": render_mod.bpy_version(),
        "passed": ok,
        "cameras": cameras,
    }
    (out_dir / "parity.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    write_markdown(report, out_dir / "parity.md")
    return report
