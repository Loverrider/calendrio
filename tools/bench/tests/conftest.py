from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from PIL import Image

from parted_bench.common import repo_root

DEMO_DIR = repo_root() / "tools" / "bench" / "subjects" / "demo-synthetic"
DEMO_PHOTOS = repo_root() / "apps" / "web" / "public" / "parted"


def tiny_png(path: Path, color=(120, 130, 140), size=(32, 32)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def base_manifest() -> dict:
    return {
        "schema": "parted-subject/1",
        "subject_id": "test-subject",
        "synthetic": True,
        "consent": {"given": True, "date": "2026-11-23", "scope": ["benchmark"]},
        "scale_reference": "none",
        "photos": [
            {"file": "front.png", "role": "front", "use": "construction"},
            {"file": "right.png", "role": "right", "use": "construction"},
            {"file": "left.png", "role": "left", "use": "construction"},
        ],
    }


@pytest.fixture
def subject_factory(tmp_path):
    """Create a subject dir with tiny distinct images and the given manifest (default: valid)."""

    def make(manifest: dict | None = None, name: str = "test-subject") -> Path:
        folder = tmp_path / name
        folder.mkdir(parents=True, exist_ok=True)
        data = manifest if manifest is not None else base_manifest()
        for index, photo in enumerate(data.get("photos", [])):
            target = folder / photo["file"]
            if not target.exists() and "file" in photo and ".." not in photo["file"]:
                tiny_png(target, color=(10 + 20 * index, 50, 90))
        (folder / "manifest.json").write_text(json.dumps(data), encoding="utf-8")
        return folder

    return make


def copy_demo_subject(dest: Path, extra_photos: list[dict] | None = None) -> Path:
    """Standalone copy of the demo subject (photos copied next to the manifest)."""
    dest.mkdir(parents=True, exist_ok=True)
    photos = []
    for role in ("front", "right", "left"):
        shutil.copy(DEMO_PHOTOS / f"demo-{role}.webp", dest / f"{role}.webp")
        photos.append({"file": f"{role}.webp", "role": role, "use": "construction",
                       "nominal_yaw_deg": {"front": 0, "right": 90, "left": -90}[role]})
    photos.extend(extra_photos or [])
    manifest = {**base_manifest(), "subject_id": dest.name, "photos": photos}
    (dest / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return dest
