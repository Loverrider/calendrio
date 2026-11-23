"""Load and validate a parted-scene/1 directory (schema + files + hashes + path safety). No bpy import."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from jsonschema import Draft202012Validator

from . import groom as groom_mod

SCHEMA_VERSION = "parted-scene/1"
GEOMETRY_FILE = "geometry.glb"
GROOM_FILE = "groom.bin"
_DEFAULT_SCHEMA = Path(__file__).resolve().parents[3] / "schema" / "parted-scene-1.schema.json"


class SceneError(Exception):
    """Scene validation failed; `problems` lists every message found."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass
class Scene:
    root: Path
    data: dict
    warnings: list[str] = field(default_factory=list)

    @property
    def cameras(self) -> list[dict]:
        return self.data["cameras"]

    def camera(self, name: str) -> dict:
        for cam in self.cameras:
            if cam["name"] == name:
                return cam
        raise KeyError(f"no camera named {name!r}; available: {[c['name'] for c in self.cameras]}")

    def path(self, rel: str) -> Path:
        return self.root / rel

    @property
    def file_hashes(self) -> dict[str, str]:
        return {f["path"]: f["sha256"] for f in self.data["files"]}


def schema_path() -> Path:
    return Path(os.environ.get("PARTED_SCHEMA", _DEFAULT_SCHEMA))


def load_schema() -> dict:
    return json.loads(schema_path().read_text(encoding="utf-8"))


def is_safe_relpath(p: str) -> bool:
    """Relative, forward-slash, no drive letter, no empty/'.'/'..' segments."""
    if not isinstance(p, str) or not p or p.startswith("/") or "\\" in p or ":" in p or "\x00" in p:
        return False
    return all(seg not in ("", ".", "..") for seg in p.split("/"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _schema_problems(data: dict) -> list[str]:
    validator = Draft202012Validator(load_schema())
    out = []
    for err in sorted(validator.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path]):
        loc = "/".join(str(p) for p in err.absolute_path) or "<root>"
        out.append(f"schema: {loc}: {err.message}")
    return out


def load_scene(path: str | Path, *, verify_files: bool = True) -> Scene:
    """Load `<path>/scene.json` (or a path to scene.json) and validate everything; raise SceneError."""
    p = Path(path)
    root = (p.parent if p.name == "scene.json" else p).resolve()
    scene_json = root / "scene.json"
    if not scene_json.is_file():
        raise SceneError([f"{scene_json} not found"])
    try:
        data = json.loads(scene_json.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SceneError([f"scene.json is not valid JSON: {exc}"]) from exc

    problems = _schema_problems(data)
    if problems:
        raise SceneError(problems)

    warnings: list[str] = []
    files = data["files"]
    listed: dict[str, dict] = {}
    for f in files:
        rel = f["path"]
        if not is_safe_relpath(rel):
            problems.append(f"files: unsafe path {rel!r}")
        if rel in listed:
            problems.append(f"files: duplicate path {rel!r}")
        listed[rel] = f
    if problems:
        raise SceneError(problems)

    required = [GEOMETRY_FILE, data["hair"]["groom_file"]] + [n["texture"] for n in data["nodes"]]
    for rel in required:
        if not is_safe_relpath(rel):
            problems.append(f"unsafe path {rel!r}")
        elif rel not in listed:
            problems.append(f"{rel!r} is not listed in files[]")

    for kind, items in (("node", data["nodes"]), ("camera", data["cameras"])):
        names = [i["name"] for i in items]
        for n in sorted({n for n in names if names.count(n) > 1}):
            problems.append(f"duplicate {kind} name {n!r}")
    for cam in data["cameras"]:
        if cam["near"] >= cam["far"]:
            problems.append(f"camera {cam['name']!r}: near >= far")
    material = data["materials"]["hair"]
    if material["parametrization"] == "color" and "color_linear" not in material:
        problems.append("materials.hair: color parametrization requires color_linear")
    if problems:
        raise SceneError(problems)

    if verify_files:
        for rel, f in listed.items():
            fp = root / rel
            try:
                resolved_ok = fp.resolve().is_relative_to(root.resolve())
            except OSError:
                resolved_ok = False
            if not resolved_ok:
                problems.append(f"{rel}: resolves outside the scene directory")
                continue
            if not fp.is_file():
                problems.append(f"{rel}: file missing")
                continue
            size = fp.stat().st_size
            if size != f["bytes"]:
                problems.append(f"{rel}: size {size} != declared {f['bytes']}")
                continue
            digest = sha256_file(fp)
            if digest != f["sha256"]:
                problems.append(f"{rel}: sha256 mismatch (file {digest[:12]}..., declared {f['sha256'][:12]}...)")
        if problems:
            raise SceneError(problems)

        try:
            header = groom_mod.read_header((root / data["hair"]["groom_file"]).read_bytes())
            full = groom_mod.read_groom(root / data["hair"]["groom_file"])
        except groom_mod.GroomError as exc:
            raise SceneError([f"{data['hair']['groom_file']}: {exc}"]) from exc
        declared = (data["hair"]["curve_count"], data["hair"]["point_count"])
        if header != declared or (full.curve_count, full.point_count) != declared:
            problems.append(f"hair counts {declared} != groom.bin header {header}")
        if problems:
            raise SceneError(problems)

        unlisted = sorted(
            str(q.relative_to(root)).replace("\\", "/")
            for q in root.rglob("*")
            if q.is_file() and q.name != "scene.json"
        )
        for rel in unlisted:
            if rel not in listed:
                warnings.append(f"file {rel} is not listed in files[]")

    return Scene(root=root, data=data, warnings=warnings)
