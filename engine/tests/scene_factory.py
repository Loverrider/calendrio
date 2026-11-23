"""Build tiny parted-scene/1 directories for tests (spheres exported with bpy's glTF exporter)."""

from __future__ import annotations

import hashlib
import importlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

from parted_engine import convert
from parted_engine import groom as groom_mod


def sphere_spec(name, center=(0.0, 0.0, 0.0), radius=1.0, color=(255, 255, 255)):
    return {"name": name, "center": center, "radius": radius, "color": color}


def camera_spec(name="front", position=(0.0, 0.0, 5.0), target=(0.0, 0.0, 0.0), up=(0.0, 1.0, 0.0),
                fov_y_deg=30.0, width=256, height=192, near=0.1, far=100.0):
    return {
        "name": name, "position": list(position), "target": list(target), "up": list(up),
        "fov_y_deg": fov_y_deg, "width": width, "height": height, "near": near, "far": far,
    }


def two_curve_groom() -> groom_mod.Groom:
    return groom_mod.Groom(
        counts=np.array([3, 2], dtype=np.uint32),
        positions=np.array([[0, 0, 0], [0, 0.1, 0], [0, 0.2, 0.05], [0.1, 0, 0], [0.1, 0.1, 0]], dtype=np.float32),
        radius=np.array([0.004, 0.003, 0.001, 0.002, 0.001], dtype=np.float32),
        root_uv=np.array([[0.25, 0.5], [0.75, 0.5]], dtype=np.float32),
        seed=np.array([7, 42], dtype=np.uint32),
    )


def export_spheres(path: Path, spheres: list[dict], segments: int = 128, rings: int = 64) -> None:
    from parted_engine import build  # imports bpy; the bmesh module only exists after that

    bmesh = importlib.import_module("bmesh")
    bpy = importlib.import_module("bpy")

    build.reset_blender()
    for s in spheres:
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=segments, v_segments=rings, radius=s["radius"], calc_uvs=True)
        mesh = bpy.data.meshes.new(s["name"])
        bm.to_mesh(mesh)
        bm.free()
        for poly in mesh.polygons:
            poly.use_smooth = True
        obj = bpy.data.objects.new(s["name"], mesh)
        bpy.context.scene.collection.objects.link(obj)
        obj.location = tuple(float(x) for x in convert.scene_to_blender(s["center"]))
    bpy.ops.export_scene.gltf(
        filepath=str(path), export_format="GLB", use_selection=False, export_materials="NONE",
        export_image_format="NONE", export_yup=True,
    )


def make_scene(root: Path, spheres: list[dict], cameras: list[dict], groom: groom_mod.Groom | None = None,
               lights: list[dict] | None = None, hair_material: dict | None = None,
               reference_web: dict[str, bytes] | None = None) -> Path:
    """Write geometry.glb, textures, groom.bin, optional reference_web/*, scene.json; return the root."""
    root.mkdir(parents=True, exist_ok=True)
    export_spheres(root / "geometry.glb", spheres)
    for s in spheres:
        Image.new("RGBA", (8, 8), tuple(s["color"]) + (255,)).save(root / f"skin_{s['name']}.png")
    groom = groom or two_curve_groom()
    groom_mod.write_groom(root / "groom.bin", groom)
    for rel, data in (reference_web or {}).items():
        (root / "reference_web").mkdir(exist_ok=True)
        (root / "reference_web" / rel).write_bytes(data)
    files = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.name != "scene.json":
            data = p.read_bytes()
            files.append({
                "path": p.relative_to(root).as_posix(),
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            })
    scene = {
        "schema": "parted-scene/1",
        "generator": {"app": "parted-web", "commit": "test", "subject_id": "synthetic_test", "synthetic": True},
        "units": {"name": "scene", "meters_per_unit": None, "meters_per_unit_status": "unknown"},
        "axes": {"up": "+Y", "face_forward": "+Z", "handedness": "right"},
        "color": {"working_space": "linear-rec709", "texture_encoding": "srgb", "output_transform": "srgb-standard"},
        "files": files,
        "nodes": [{"name": s["name"], "material": "skin", "texture": f"skin_{s['name']}.png"} for s in spheres],
        "geometry_file": "geometry.glb",
        "materials": {
            "skin": {"model": "photo_emission", "status": "estimated"},
            "hair": hair_material or {
                "model": "chiang", "parametrization": "color", "color_linear": [0.2, 0.1, 0.05],
                "roughness_longitudinal": 0.3, "roughness_azimuthal": 0.3, "ior": 1.55,
                "cuticle_tilt_deg": 2.0, "status": "estimated",
            },
        },
        "hair": {"engine": "fibres", "hair_state": "current", "groom_file": "groom.bin",
                 "curve_count": groom.curve_count, "point_count": groom.point_count},
        "cameras": cameras,
        "lights": lights or [],
        "background": {"transparent": True},
    }
    (root / "scene.json").write_text(json.dumps(scene, indent=2), encoding="utf-8")
    return root


def rewrite_scene_json(root: Path, mutate) -> None:
    p = root / "scene.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    mutate(data)
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")
