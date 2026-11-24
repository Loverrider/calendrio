"""Synthetic subject rigs: perspective camera maths, ground truth and manifest records (no bpy import).

Conventions (documented in engine/README.md):
- Scene axes: right-handed, +Y up, the face looks towards +Z. The subject's right is -X.
- Rig angles follow the bench convention: yaw 0 = frontal, positive yaw = camera towards the subject's
  right (right +90, left -90, back 180), positive pitch = camera above. Camera centre =
  target + d * (-sin(yaw) cos(pitch), sin(pitch), cos(yaw) cos(pitch)); the camera looks at the target.
- roll_deg rotates the camera up vector towards the camera right vector (positive = the camera banks
  clockwise, the image content turns counter-clockwise).
- Ground-truth cameras use the OpenCV convention: x right, y down, z forward, pixel (0, 0) is the top-left
  corner of the top-left pixel (pixel centres at +0.5). X_cam = R X_scene + t, pixel = K X_cam / z.
- Focal length: f_px = focal35 * diag_px / 43.27 (diag_px = hypot(width, height), 43.27 mm = diagonal of
  a 36 x 24 mm frame), square pixels, principal point at the image centre, no distortion.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

from .convert import linear_to_srgb

FULL_FRAME_DIAGONAL_MM = 43.27
TARGET_FACE_HEIGHT_M = 0.185
FRONT_MIDLINE_FRACTION = 0.02

# role -> manifest "use"
ROLE_USE = {
    "front": "construction",
    "right": "construction",
    "left": "construction",
    "three_quarter_left": "validation",
    "three_quarter_right": "validation",
    "back": "validation",
    "top": "validation",
    "front_reshot": "noise_floor",
}
REQUIRED_ROLES = ("front", "right", "left")

EXIF_IFD = 0x8769
TAG_FOCAL_LENGTH = 0x920A
TAG_PIXEL_X = 0xA002
TAG_PIXEL_Y = 0xA003
TAG_FOCAL_35 = 0xA405
TAG_MAKE = 0x010F
TAG_MODEL = 0x0110
TAG_ORIENTATION = 0x0112


class RigError(ValueError):
    pass


@dataclass
class RigCamera:
    role: str
    yaw_deg: float
    pitch_deg: float
    roll_deg: float
    distance_m: float
    focal35: float
    width: int
    height: int
    nominal_yaw_deg: float
    nominal_pitch_deg: float


@dataclass
class Rig:
    name: str
    description: str
    background_srgb: str
    crop_factor: float
    meters_per_unit: float | None
    target: list[float] | None
    cameras: list[RigCamera] = field(default_factory=list)


_DEFAULTS = {"yaw_deg": 0.0, "pitch_deg": 0.0, "roll_deg": 0.0}


def load_rig(path: str | Path) -> Rig:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RigError(f"cannot read rig {path}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("cameras"), list) or not raw["cameras"]:
        raise RigError("rig needs a non-empty 'cameras' list")
    defaults = {**_DEFAULTS, **raw.get("defaults", {})}
    cameras: list[RigCamera] = []
    for i, entry in enumerate(raw["cameras"]):
        merged = {**defaults, **entry}
        role = merged.get("role")
        if role not in ROLE_USE:
            raise RigError(f"cameras[{i}]: unknown role {role!r}; allowed: {sorted(ROLE_USE)}")
        if any(c.role == role for c in cameras):
            raise RigError(f"cameras[{i}]: duplicate role {role!r}")
        missing = [k for k in ("distance_m", "focal35", "width", "height") if k not in merged]
        if missing:
            raise RigError(f"cameras[{i}] ({role}): missing {missing}")
        cam = RigCamera(
            role=role,
            yaw_deg=float(merged["yaw_deg"]),
            pitch_deg=float(merged["pitch_deg"]),
            roll_deg=float(merged["roll_deg"]),
            distance_m=float(merged["distance_m"]),
            focal35=float(merged["focal35"]),
            width=int(merged["width"]),
            height=int(merged["height"]),
            nominal_yaw_deg=float(merged.get("nominal_yaw_deg", merged["yaw_deg"])),
            nominal_pitch_deg=float(merged.get("nominal_pitch_deg", merged["pitch_deg"])),
        )
        if min(cam.distance_m, cam.focal35) <= 0 or min(cam.width, cam.height) < 16:
            raise RigError(f"cameras[{i}] ({role}): distance, focal35 and image size must be positive")
        cameras.append(cam)
    roles = {c.role for c in cameras}
    for role in REQUIRED_ROLES:
        if role not in roles:
            raise RigError(f"rig must contain the construction role {role!r}")
    mpu = raw.get("meters_per_unit")
    target = raw.get("target")
    if target is not None and (not isinstance(target, list) or len(target) != 3):
        raise RigError("'target' must be [x, y, z] in scene units")
    return Rig(
        name=str(raw.get("name", Path(path).stem)),
        description=str(raw.get("description", "")),
        background_srgb=str(raw.get("background_srgb", "#a0a0a0")),
        crop_factor=float(raw.get("crop_factor", 1.0)),
        meters_per_unit=None if mpu is None else float(mpu),
        target=None if target is None else [float(v) for v in target],
        cameras=cameras,
    )


# --------------------------------------------------------------------------------------- scale and target


def face_height_units(head_vertices: np.ndarray) -> float:
    """Face height of the head node in scene units.

    Vertices on the front midline region (|x| < 2% of the head width, z > 0): max y - min y, i.e. from the
    top of the forehead/scalp edge of that strip down to the chin. meters_per_unit = 0.185 m / this value.
    """
    v = np.asarray(head_vertices, dtype=np.float64)
    width = float(v[:, 0].max() - v[:, 0].min())
    strip = v[(np.abs(v[:, 0]) < FRONT_MIDLINE_FRACTION * width) & (v[:, 2] > 0.0)]
    if len(strip) < 2:
        raise RigError("no head vertices on the front midline region (|x| < 2% of the width, z > 0)")
    height = float(strip[:, 1].max() - strip[:, 1].min())
    if height <= 0:
        raise RigError("front midline face height is zero")
    return height


def meters_per_unit_from_face(face_height: float) -> float:
    return TARGET_FACE_HEIGHT_M / face_height


def bbox_centre(vertices: np.ndarray) -> list[float]:
    v = np.asarray(vertices, dtype=np.float64)
    return [float(x) for x in (v.min(axis=0) + v.max(axis=0)) / 2.0]


# --------------------------------------------------------------------------------------- cameras


def focal_px(focal35: float, width: int, height: int) -> float:
    return focal35 * math.hypot(width, height) / FULL_FRAME_DIAGONAL_MM


def fov_y_deg(focal_pixels: float, height: int) -> float:
    return math.degrees(2.0 * math.atan((height / 2.0) / focal_pixels))


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


def camera_position(target, yaw_deg: float, pitch_deg: float, distance: float) -> np.ndarray:
    yaw, pitch = math.radians(yaw_deg), math.radians(pitch_deg)
    d = np.array([-math.sin(yaw) * math.cos(pitch), math.sin(pitch), math.cos(yaw) * math.cos(pitch)])
    return np.asarray(target, dtype=np.float64) + distance * d


def rolled_up(position, target, roll_deg: float) -> np.ndarray:
    """World up vector rotated by roll_deg towards the camera right vector (see module docstring)."""
    f = _unit(np.asarray(target, float) - np.asarray(position, float))
    right = _unit(np.cross(f, [0.0, 1.0, 0.0]))
    up = np.cross(right, f)
    roll = math.radians(roll_deg)
    return math.cos(roll) * up + math.sin(roll) * right


def extrinsics(position, target, up) -> tuple[np.ndarray, np.ndarray]:
    """(R, t) scene -> OpenCV camera for a look-at camera."""
    pos = np.asarray(position, dtype=np.float64)
    f = _unit(np.asarray(target, dtype=np.float64) - pos)
    right = _unit(np.cross(f, np.asarray(up, dtype=np.float64)))
    true_up = np.cross(right, f)
    rot = np.stack([right, -true_up, f])
    return rot, -rot @ pos


def intrinsic_matrix(focal_pixels: float, width: int, height: int) -> np.ndarray:
    return np.array([[focal_pixels, 0.0, width / 2.0], [0.0, focal_pixels, height / 2.0], [0.0, 0.0, 1.0]])


def project(k: np.ndarray, rot: np.ndarray, t: np.ndarray, points) -> np.ndarray:
    """Pixel coordinates (N, 2) of scene points."""
    p = np.atleast_2d(np.asarray(points, dtype=np.float64))
    cam = p @ rot.T + t
    pix = cam @ k.T
    return pix[:, :2] / pix[:, 2:3]


def build_cameras(rig: Rig, target, meters_per_unit: float) -> tuple[list[dict], list[dict]]:
    """(scene.json camera dicts for the renderer, ground-truth camera records), in rig order."""
    scene_cams, gt_cams = [], []
    for cam in rig.cameras:
        distance = cam.distance_m / meters_per_unit
        pos = camera_position(target, cam.yaw_deg, cam.pitch_deg, distance)
        up = rolled_up(pos, target, cam.roll_deg)
        fpx = focal_px(cam.focal35, cam.width, cam.height)
        rot, t = extrinsics(pos, target, up)
        near, far = 0.2 * distance, 4.0 * distance
        scene_cams.append(
            {
                "name": cam.role,
                "yaw_deg": cam.yaw_deg,
                "pitch_deg": cam.pitch_deg,
                "position": [float(x) for x in pos],
                "target": [float(x) for x in target],
                "up": [float(x) for x in up],
                "fov_y_deg": fov_y_deg(fpx, cam.height),
                "width": cam.width,
                "height": cam.height,
                "near": near,
                "far": far,
            }
        )
        gt_cams.append(
            {
                "role": cam.role,
                "file": f"{cam.role}.jpg",
                "K": intrinsic_matrix(fpx, cam.width, cam.height).tolist(),
                "R": rot.tolist(),
                "t": t.tolist(),
                "focal_px": fpx,
                "focal35": cam.focal35,
                "width": cam.width,
                "height": cam.height,
                "position": [float(x) for x in pos],
                "yaw_deg": cam.yaw_deg,
                "pitch_deg": cam.pitch_deg,
                "roll_deg": cam.roll_deg,
                "distance_m": cam.distance_m,
                "distance_units": distance,
            }
        )
    return scene_cams, gt_cams


# --------------------------------------------------------------------------------------- photo + EXIF


def composite_on_background(rgba: np.ndarray, background_linear: np.ndarray) -> np.ndarray:
    """Linear premultiplied RGBA float -> opaque sRGB uint8 over a flat linear background colour."""
    a = np.clip(rgba[..., 3:4].astype(np.float64), 0.0, 1.0)
    rgb = rgba[..., :3].astype(np.float64) + (1.0 - a) * np.asarray(background_linear, dtype=np.float64)
    return np.rint(linear_to_srgb(rgb) * 255.0).astype(np.uint8)


def write_photo_jpeg(rgb_u8: np.ndarray, path: Path, *, focal35: float, crop_factor: float) -> None:
    """JPEG quality 95 with EXIF FocalLength (= focal35 / crop_factor, mm) and FocalLengthIn35mmFilm."""
    height, width = rgb_u8.shape[:2]
    img = Image.fromarray(rgb_u8, "RGB")
    exif = Image.Exif()
    exif[TAG_MAKE] = "Parted"
    exif[TAG_MODEL] = "parted-engine synth"
    exif[TAG_ORIENTATION] = 1
    ifd = exif.get_ifd(EXIF_IFD)
    ifd[TAG_FOCAL_LENGTH] = round(focal35 / crop_factor, 3)
    ifd[TAG_FOCAL_35] = round(focal35)
    ifd[TAG_PIXEL_X] = width
    ifd[TAG_PIXEL_Y] = height
    img.save(path, "JPEG", quality=95, exif=exif)


def read_photo_exif(path: Path) -> dict:
    """FocalLength (mm), FocalLengthIn35mmFilm (mm), Orientation and pixel size from a JPEG's EXIF."""
    with Image.open(path) as img:
        exif = img.getexif()
        ifd = exif.get_ifd(EXIF_IFD)
        focal = ifd.get(TAG_FOCAL_LENGTH)
        return {
            "focal_length_mm": None if focal is None else float(focal),
            "focal_length_35mm": ifd.get(TAG_FOCAL_35),
            "orientation": exif.get(TAG_ORIENTATION),
            "pixel_width": ifd.get(TAG_PIXEL_X),
            "pixel_height": ifd.get(TAG_PIXEL_Y),
        }


# --------------------------------------------------------------------------------------- manifest + GT


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_manifest(rig: Rig, date: str, photo_sha: dict[str, str], spp: int) -> dict:
    photos = []
    for cam in rig.cameras:
        photos.append(
            {
                "file": f"{cam.role}.jpg",
                "role": cam.role,
                "use": ROLE_USE[cam.role],
                "nominal_yaw_deg": cam.nominal_yaw_deg,
                "nominal_pitch_deg": cam.nominal_pitch_deg,
                "sha256": photo_sha[cam.role],
            }
        )
    return {
        "schema": "parted-subject/1",
        "subject_id": rig.name,
        "synthetic": True,
        "consent": {
            "given": True,
            "date": date,
            "scope": ["benchmark"],
            "note": "Synthetic subject rendered by parted-engine synth: no personal data.",
        },
        "capture": {
            "device": "parted-engine synth (Blender Cycles)",
            "notes": f"{rig.description} Rendered at {spp} spp; ground truth in ground_truth.json.".strip(),
        },
        "scale_reference": "none",
        "photos": photos,
    }


def build_ground_truth(
    *,
    rig: Rig,
    meters_per_unit: float,
    face_height: float,
    target,
    gt_cameras: list[dict],
    scene_json_sha256: str,
    geometry_sha256: str,
    photo_sha: dict[str, str],
    render_info: dict,
) -> dict:
    cameras = [{**c, "sha256": photo_sha[c["role"]]} for c in gt_cameras]
    return {
        "schema": "parted-ground-truth/1",
        "subject_id": rig.name,
        "rig": rig.name,
        "meters_per_unit": meters_per_unit,
        "meters_per_unit_rule": (
            f"{TARGET_FACE_HEIGHT_M} m / face height; face height = max y - min y of the head node vertices with "
            f"|x| < {FRONT_MIDLINE_FRACTION:.0%} of the head width and z > 0 (front midline strip)"
        ),
        "face_height_units": face_height,
        "head_target": [float(x) for x in target],
        "scene_sha256": scene_json_sha256,
        "mesh_sha256": geometry_sha256,
        "mesh": "geometry.glb",
        "camera_convention": "OpenCV: x right, y down, z forward; X_cam = R X_scene + t; pixel = K X_cam / z",
        "cameras": cameras,
        "render": render_info,
    }
