"""End-to-end benchmark of one subject against the renders of one engine."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from . import align as align_mod
from . import metrics as M
from .common import (
    BenchError,
    ensure_image_output_allowed,
    git_info,
    package_versions,
    sha256_file,
    write_json,
)
from .keys import (
    CURRENT_HAIR,
    GROUP_ORDER,
    HAIR_DEPENDENT_REGIONS,
    INFO_KEYS,
    NOT_COMPARABLE_REASON,
    RATIO_EXCLUDED,
    TARGET_CUT,
    loss,
)
from .manifest import load_manifest, photo_path, validate_subject
from .models import face_landmarks, lpips_model, model_hashes, seed_everything, segment_categories
from .regions import HAIRLINE_BAND_FRACTION, region_masks

RESULT_SCHEMA = "parted-bench-result/1"
PROCESS_MAX_SIDE = 1024
LANDMARK_MAX_YAW_DEG = 50.0
DEFAULT_YAW = {
    "front": 0.0, "front_reshot": 0.0, "right": 90.0, "left": 90.0,
    "three_quarter_left": 45.0, "three_quarter_right": 45.0, "back": 180.0, "top": 0.0,
}
NO_LANDMARK_ROLES = {"back", "top"}
VIEW_USES = {"construction": "construction", "validation": "validation"}


@dataclass
class Prepared:
    rgb: np.ndarray  # uint8 HxWx3
    fg: np.ndarray  # bool HxW (render foreground; all True for photos)
    cats: np.ndarray
    landmarks: np.ndarray | None
    source_size: tuple[int, int]


def load_image(path: Path, max_side: int = PROCESS_MAX_SIDE) -> tuple[np.ndarray, np.ndarray, tuple[int, int]]:
    """RGB uint8 (EXIF-rotated, downscaled to max_side) + foreground mask (alpha) + original size (w, h)."""
    with Image.open(path) as opened:
        image = ImageOps.exif_transpose(opened)
        has_alpha = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
        arr = np.array(image.convert("RGBA"))
    source_size = (arr.shape[1], arr.shape[0])
    alpha = arr[..., 3]
    fg = alpha >= 128 if (has_alpha and alpha.min() < 255) else np.ones(alpha.shape, bool)
    weight = alpha[..., None].astype(np.float32) / 255.0
    rgb = np.rint(arr[..., :3] * weight + 128.0 * (1.0 - weight)).astype(np.uint8) if has_alpha else arr[..., :3]
    scale = max_side / max(rgb.shape[:2])
    if scale < 1.0:
        size = (round(rgb.shape[1] * scale), round(rgb.shape[0] * scale))
        rgb = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA)
        fg = cv2.resize(fg.astype(np.uint8) * 255, size, interpolation=cv2.INTER_AREA) >= 128
    return np.ascontiguousarray(rgb), fg, source_size


def prepare(path: Path) -> Prepared:
    rgb, fg, size = load_image(path)
    return Prepared(rgb, fg, segment_categories(rgb), face_landmarks(rgb), size)


def _gray(rgb: np.ndarray) -> np.ndarray:
    return (rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114).astype(np.float32)


def landmarks_allowed(role: str, yaw_deg: float | None) -> bool:
    if role in NO_LANDMARK_ROLES:
        return False
    yaw = abs(yaw_deg) if yaw_deg is not None else DEFAULT_YAW.get(role, 0.0)
    return yaw <= LANDMARK_MAX_YAW_DEG


def compare(
    ref: Prepared,
    cand: Prepared,
    allow_landmarks: bool,
    wb_gains: np.ndarray | None,
    cand_is_photo: bool,
    hair_comparable: bool,
    debug: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Metrics of the candidate (render, or second photo) against the reference photo, per region."""
    height, width = ref.rgb.shape[:2]
    ref_regions = region_masks(ref.cats)
    al = align_mod.align(
        cand.landmarks, ref.landmarks, region_masks(cand.cats)["head"], ref_regions["head"], allow_landmarks
    )
    matrix = al.matrix

    def warp(img: np.ndarray, interp: int, border: Any) -> np.ndarray:
        return cv2.warpAffine(img, matrix, (width, height), flags=interp, borderMode=cv2.BORDER_CONSTANT, borderValue=border)

    cand_rgb = warp(cand.rgb, cv2.INTER_LINEAR, (128, 128, 128))
    valid = warp(cand.fg.astype(np.uint8) * 255, cv2.INTER_NEAREST, 0) > 0
    cand_regions = region_masks(warp(cand.cats, cv2.INTER_NEAREST, 0))

    ref_f = ref.rgb.astype(np.float64) / 255.0
    cand_f = cand_rgb.astype(np.float64) / 255.0
    if wb_gains is not None:
        ref_f = M.apply_white_balance(ref_f, wb_gains)
        if cand_is_photo:
            cand_f = M.apply_white_balance(cand_f, wb_gains)

    tolerance = M.BOUNDARY_TOLERANCE_FRACTION * float(np.hypot(width, height))
    regions: dict[str, Any] = {}
    for name, ref_mask in ref_regions.items():
        metric_mask = ref_mask & valid
        comparable = hair_comparable or name not in HAIR_DEPENDENT_REGIONS
        entry: dict[str, Any] = {
            "area_px": int(ref_mask.sum()),
            "metric_pixels": int(metric_mask.sum()),
            "comparable": comparable,
        }
        if not comparable:
            entry["reason"] = NOT_COMPARABLE_REASON
        entry.update(M.photometric_metrics(ref_f, cand_f, metric_mask))
        if name in ("head", "hair", "face_skin"):
            entry["iou"] = M.iou(cand_regions[name], ref_mask)
            entry["boundary_f"] = M.boundary_fscore(cand_regions[name], ref_mask, tolerance)
        if name == "hair":
            entry.update(M.orientation_error(_gray(ref_f), _gray(cand_f), metric_mask))
        regions[name] = entry

    landmarks: dict[str, Any] = {"comparable": True}
    if al.info["landmarks_found"]["reference"] and al.info["landmarks_found"]["candidate"] and allow_landmarks:
        landmarks.update(M.landmark_error(align_mod.apply_matrix(matrix, cand.landmarks), ref.landmarks))
        landmarks["n_landmarks"] = 468
        landmarks["error_measured_after_landmark_alignment"] = al.used_landmarks
    regions["landmarks"] = landmarks

    if debug is not None:
        sheet = np.concatenate([ref.rgb, cand_rgb, ((ref.rgb.astype(np.uint16) + cand_rgb) // 2).astype(np.uint8)], axis=1)
        debug["sheet"] = sheet
    return {"alignment": al.to_json(), "regions": regions}


# ---------------------------------------------------------------- renders

def load_renders(renders_dir: Path, engine: str) -> dict[str, dict[str, Any]]:
    base = renders_dir / engine
    if not base.is_dir():
        raise BenchError(f"renders for engine '{engine}' not found: {base}")
    run_hair_state = TARGET_CUT
    run_json = renders_dir / "run.json"
    if run_json.is_file():
        run_hair_state = json.loads(run_json.read_text(encoding="utf-8")).get("hair_state", TARGET_CUT)
    found: dict[str, dict[str, Any]] = {}
    poses = base / "poses.json"
    if poses.is_file():
        for entry in json.loads(poses.read_text(encoding="utf-8")):
            path = base / entry["file"]
            if path.is_file():
                found[entry["role"]] = {
                    "path": path,
                    "pose": {k: entry[k] for k in ("yawDeg", "pitchDeg", "fovDeg") if k in entry},
                    "hair_state": entry.get("hair_state", run_hair_state),
                }
    else:
        for path in sorted(base.glob("*.png")):
            found[path.stem] = {"path": path, "pose": {}, "hair_state": run_hair_state}
    return found


# ---------------------------------------------------------------- subject run

def _ratios(views: list[dict[str, Any]]) -> dict[str, dict[str, float | None]]:
    def collect(group: str) -> dict[tuple[str, str], list[float]]:
        values: dict[tuple[str, str], list[float]] = {}
        for view in (v for v in views if v["group"] == group):
            for region, entry in view["regions"].items():
                if not entry.get("comparable", True):
                    continue
                for key, value in entry.items():
                    if isinstance(value, (int, float)) and not isinstance(value, bool) and key not in INFO_KEYS | RATIO_EXCLUDED:
                        values.setdefault((region, key), []).append(loss(key, value))
        return values

    validation, noise = collect("validation"), collect("noise_floor")
    out: dict[str, dict[str, float | None]] = {}
    for (region, key), vals in sorted(validation.items()):
        if (region, key) in noise:
            denominator = float(np.mean(noise[(region, key)]))
            out.setdefault(region, {})[key] = float(np.mean(vals)) / denominator if denominator > 1e-9 else None
    return out


def run_subject(
    subject_dir: Path,
    renders_dir: Path,
    engine: str,
    out_dir: Path,
    debug_dir: Path | None = None,
) -> Path:
    check = validate_subject(subject_dir)
    if not check.ok:
        raise BenchError("manifest is not valid:\n  " + "\n  ".join(check.errors))
    manifest = load_manifest(subject_dir)
    synthetic = manifest["synthetic"]
    if debug_dir is not None:
        ensure_image_output_allowed(debug_dir, synthetic)

    seed_everything()
    lpips_model()
    renders = load_renders(renders_dir, engine)

    photos = manifest["photos"]
    gains = None
    wb: dict[str, Any] = {"applied": False, "method": "none", "flag": "no gray_card photo: colours not white-balanced"}
    for photo in photos:
        if photo["role"] == "gray_card":
            rgb, _, _ = load_image(photo_path(subject_dir, photo))
            gains = M.white_balance_gains(rgb.astype(np.float64) / 255.0)
            wb = {"applied": True, "method": "gray_card central crop, linear-RGB channel gains on real photos", "gains": gains}
            break

    views: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    prepared: dict[int, Prepared] = {}
    counts: dict[str, int] = {}

    def photo_prepared(index: int) -> Prepared:
        if index not in prepared:
            prepared[index] = prepare(photo_path(subject_dir, photos[index]))
        return prepared[index]

    def photo_info(index: int, prep: Prepared) -> dict[str, Any]:
        photo = photos[index]
        return {
            "file": photo["file"],
            "sha256": sha256_file(photo_path(subject_dir, photo)),
            "width": prep.source_size[0],
            "height": prep.source_size[1],
            "processing_size": [prep.rgb.shape[1], prep.rgb.shape[0]],
            "nominal_yaw_deg": photo.get("nominal_yaw_deg"),
            "nominal_pitch_deg": photo.get("nominal_pitch_deg"),
        }

    def save_debug(view_id: str, dbg: dict[str, Any]) -> None:
        if debug_dir is not None:
            debug_dir.mkdir(parents=True, exist_ok=True)
            Image.fromarray(dbg["sheet"]).save(debug_dir / f"{manifest['subject_id']}.{engine}.{view_id}.png")

    for index, photo in enumerate(photos):
        group = VIEW_USES.get(photo["use"])
        if group is None:
            continue
        role = photo["role"]
        if role not in renders:
            skipped.append({"role": role, "reason": f"no render for this role in {renders_dir / engine}"})
            continue
        counts[role] = counts.get(role, 0) + 1
        view_id = role if counts[role] == 1 else f"{role}-{counts[role]}"
        ref = photo_prepared(index)
        render = renders[role]
        cand = prepare(render["path"])
        hair_state = render["hair_state"]
        dbg: dict[str, Any] | None = {} if debug_dir is not None else None
        result = compare(
            ref, cand, landmarks_allowed(role, photo.get("nominal_yaw_deg")), gains, False,
            hair_state == CURRENT_HAIR, dbg,
        )
        if dbg is not None:
            save_debug(view_id, dbg)
        views.append({
            "id": view_id,
            "role": role,
            "group": group,
            "photo": photo_info(index, ref),
            "render": {"file": render["path"].name, "pose": render["pose"], "hair_state": hair_state,
                       "width": cand.source_size[0], "height": cand.source_size[1]},
            **result,
        })

    # noise floor: front (construction) vs front_reshot (no render involved)
    front = next((i for i, p in enumerate(photos) if p["role"] == "front" and p["use"] == "construction"), None)
    for index, photo in enumerate(photos):
        if photo["use"] != "noise_floor" or photo["role"] != "front_reshot" or front is None:
            continue
        ref, cand = photo_prepared(front), photo_prepared(index)
        dbg = {} if debug_dir is not None else None
        result = compare(ref, cand, True, gains, True, True, dbg)
        if dbg is not None:
            save_debug(f"noise_floor-{index}", dbg)
        views.append({
            "id": f"noise_floor-{photo['role']}" + ("" if not any(v["group"] == "noise_floor" for v in views) else f"-{index}"),
            "role": photo["role"],
            "group": "noise_floor",
            "photo": photo_info(front, ref),
            "candidate_photo": photo_info(index, cand),
            **result,
        })

    if not views:
        raise BenchError("no view could be evaluated (no matching renders / photos)")
    views.sort(key=lambda v: (GROUP_ORDER.index(v["group"]), v["id"]))
    ratios = _ratios(views)
    states = {v["render"]["hair_state"] for v in views if "render" in v}

    result = {
        "schema": RESULT_SCHEMA,
        "subject_id": manifest["subject_id"],
        "synthetic": synthetic,
        "engine": engine,
        "render_hair_state": (states.pop() if len(states) == 1 else "mixed"),
        "scale_reference": manifest["scale_reference"],
        "white_balance": wb,
        "views": views,
        "skipped_views": skipped,
        "ratio_validation_over_noise_floor": ratios,
        "notes": {
            "construction": "training-view fit (these photos built the model): NOT a validation",
            "pose": "nominal angles; 2D similarity alignment only",
            "hairline_band_fraction_of_face_skin_height": HAIRLINE_BAND_FRACTION,
        },
        "provenance": {
            "git": git_info(),
            "versions": package_versions(),
            "models_sha256": model_hashes(),
            "metric_config": M.METRIC_CONFIG,
            "processing_max_side_px": PROCESS_MAX_SIDE,
            "landmark_max_yaw_deg": LANDMARK_MAX_YAW_DEG,
            "deterministic": {"seed": 0, "torch_deterministic_algorithms": True, "threads": 1},
        },
    }
    target = out_dir / "subjects" / f"{manifest['subject_id']}.{engine}.json"
    write_json(target, result)
    return target
