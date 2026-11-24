"""Synthetic benchmark subject: render a known head from known perspective cameras (needs bpy)."""

from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

from . import convert, glb
from . import scene as scene_mod
from . import synth_rig as rig_mod
from .render import Session, bpy_version
from .scene import GEOMETRY_FILE, Scene


class SynthError(RuntimeError):
    pass


def head_mesh(meshes: list[glb.Mesh]) -> glb.Mesh:
    for mesh in meshes:
        if mesh.name == "head":
            return mesh
    raise SynthError(f"geometry.glb has no node named 'head'; found {[m.name for m in meshes]}")


def run_synth(
    scene: Scene,
    rig: rig_mod.Rig,
    out_dir: Path,
    *,
    spp: int = 128,
    seed: int = 0,
    device: str = "auto",
    date: str | None = None,
) -> dict:
    """Render every rig camera of `scene` into `out_dir` (photos, manifest.json, ground_truth.json, mesh)."""
    meshes = glb.read_meshes(scene.path(GEOMETRY_FILE))
    head = head_mesh(meshes)
    face_height = rig_mod.face_height_units(head.vertices)
    mpu = rig.meters_per_unit or rig_mod.meters_per_unit_from_face(face_height)
    target = rig.target or rig_mod.bbox_centre(head.vertices)
    scene_cams, gt_cams = rig_mod.build_cameras(rig, target, mpu)

    data = {**scene.data, "cameras": scene_cams}
    problems = scene_mod._schema_problems(data)
    if problems:
        raise scene_mod.SceneError(problems)
    session = Session(Scene(root=scene.root, data=data, warnings=scene.warnings), device=device, seed=seed)

    out_dir.mkdir(parents=True, exist_ok=True)
    background = convert.hex_to_linear(rig.background_srgb)
    photo_sha: dict[str, str] = {}
    seconds: dict[str, float] = {}
    for index, cam in enumerate(rig.cameras):
        session.seed = seed + index  # independent noise per photo, still deterministic
        result = session.render(cam.role, spp=spp, hair=True, denoise=False)
        rgb = rig_mod.composite_on_background(result.rgba, background)
        path = out_dir / f"{cam.role}.jpg"
        rig_mod.write_photo_jpeg(rgb, path, focal35=cam.focal35, crop_factor=rig.crop_factor)
        photo_sha[cam.role] = scene_mod.sha256_file(path)
        seconds[cam.role] = round(result.seconds, 2)
        print(f"{cam.role}: {cam.width}x{cam.height} {cam.focal35:g} mm eq {spp} spp {session.device.kind} {result.seconds:.1f}s")

    shutil.copyfile(scene.path(GEOMETRY_FILE), out_dir / "geometry.glb")
    manifest = rig_mod.build_manifest(rig, date or dt.date.today().isoformat(), photo_sha, spp)
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    truth = rig_mod.build_ground_truth(
        rig=rig,
        meters_per_unit=mpu,
        face_height=face_height,
        target=target,
        gt_cameras=gt_cams,
        scene_json_sha256=scene_mod.sha256_file(scene.path("scene.json")),
        geometry_sha256=scene_mod.sha256_file(scene.path(GEOMETRY_FILE)),
        photo_sha=photo_sha,
        render_info={
            "bpy_version": bpy_version(),
            "device": {"kind": session.device.kind, "name": session.device.name},
            "spp": spp,
            "seed": seed,
            "background_srgb": rig.background_srgb,
            "crop_factor": rig.crop_factor,
            "seconds": seconds,
            "scene_files_sha256": scene.file_hashes,
        },
    )
    (out_dir / "ground_truth.json").write_text(json.dumps(truth, indent=2) + "\n", encoding="utf-8")
    return truth
