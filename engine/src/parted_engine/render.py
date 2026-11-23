"""Cycles rendering: device selection, EXR/PNG I/O and a render Session over a built scene."""

from __future__ import annotations

import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import bpy
import numpy as np
from PIL import Image

from . import build, convert
from .scene import Scene


class DeviceError(RuntimeError):
    pass


@dataclass
class DeviceInfo:
    kind: str  # OPTIX, CUDA or CPU
    name: str | None  # GPU name (None for CPU)


def _gpu_devices(kind: str) -> list:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = kind
    if hasattr(prefs, "refresh_devices"):
        prefs.refresh_devices()
    else:
        prefs.get_devices()
    return [d for d in prefs.devices if d.type == kind]


def select_device(sc: bpy.types.Scene, requested: str = "auto") -> DeviceInfo:
    """auto = OptiX if available, else CUDA, else CPU. gpu = OptiX/CUDA or DeviceError. cpu = CPU."""
    if requested not in ("auto", "gpu", "cpu"):
        raise DeviceError(f"unknown device {requested!r}")
    if requested != "cpu":
        for kind in ("OPTIX", "CUDA"):
            try:
                devs = _gpu_devices(kind)
            except (RuntimeError, TypeError, ValueError):  # driver/backend not usable
                devs = []
            if devs:
                prefs = bpy.context.preferences.addons["cycles"].preferences
                for d in prefs.devices:
                    d.use = d.type == kind
                sc.cycles.device = "GPU"
                return DeviceInfo(kind, devs[0].name)
        if requested == "gpu":
            raise DeviceError("no OptiX/CUDA device available")
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "NONE"
    sc.cycles.device = "CPU"
    return DeviceInfo("CPU", None)


# --------------------------------------------------------------------------------------- image I/O


def read_exr(path: str | Path) -> np.ndarray:
    """Read a float RGBA image with bpy; returns (h, w, 4) float32, top row first."""
    img = bpy.data.images.load(str(path), check_existing=False)
    try:
        w, h = img.size
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
    finally:
        bpy.data.images.remove(img)
    return np.ascontiguousarray(buf.reshape(h, w, 4)[::-1])


def rgba_to_srgb8(rgba: np.ndarray) -> np.ndarray:
    """Linear premultiplied RGBA float -> straight-alpha sRGB (plain OETF, Standard transform) uint8."""
    a = rgba[..., 3:4].astype(np.float64)
    rgb = np.divide(rgba[..., :3], a, out=np.zeros(rgba[..., :3].shape), where=a > 1e-6)
    out = np.concatenate([convert.linear_to_srgb(rgb), np.clip(a, 0.0, 1.0)], axis=-1)
    return np.rint(out * 255.0).astype(np.uint8)


def write_png(rgba: np.ndarray, path: str | Path) -> None:
    Image.fromarray(rgba_to_srgb8(rgba), "RGBA").save(path, compress_level=6)


def render_current(sc: bpy.types.Scene, camera: bpy.types.Object, width: int, height: int,
                   exr_path: str | Path) -> np.ndarray:
    """Render `camera` of the bpy scene to a linear RGBA32 EXR file and return it as an array."""
    sc.camera = camera
    sc.render.resolution_x = int(width)
    sc.render.resolution_y = int(height)
    im = sc.render.image_settings
    im.file_format = "OPEN_EXR"
    im.color_mode = "RGBA"
    im.color_depth = "32"
    im.exr_codec = "ZIP"
    sc.render.filepath = str(exr_path)
    bpy.ops.render.render(write_still=True)
    return read_exr(exr_path)


# --------------------------------------------------------------------------------------- session


@dataclass
class RenderResult:
    rgba: np.ndarray  # (h, w, 4) float32 linear, alpha-premultiplied as written by Cycles
    seconds: float


class Session:
    """A scene built once in Blender, rendered from any of its cameras with or without hair."""

    def __init__(self, scene: Scene, *, device: str = "auto", seed: int = 0, transparent: bool = True):
        self.scene = scene
        self.seed = seed
        self.built = build.build_scene(scene, hair=True, transparent=transparent)
        self.device = select_device(self.built.bpy_scene, device)

    def render(self, camera: str, *, spp: int, hair: bool = True, denoise: bool = False,
               exr_path: str | Path | None = None) -> RenderResult:
        cam = self.scene.camera(camera)
        sc = self.built.bpy_scene
        build.configure_cycles(sc, spp=spp, seed=self.seed, denoise=denoise)
        if self.built.hair is not None:
            self.built.hair.hide_render = not hair
        tmp = None
        if exr_path is None:
            tmp = tempfile.TemporaryDirectory()
            exr_path = Path(tmp.name) / "render.exr"
        try:
            t0 = time.perf_counter()
            rgba = render_current(sc, self.built.cameras[camera], cam["width"], cam["height"], exr_path)
            seconds = time.perf_counter() - t0
        finally:
            if tmp is not None:
                tmp.cleanup()
        return RenderResult(rgba, seconds)


def bpy_version() -> str:
    return bpy.app.version_string
