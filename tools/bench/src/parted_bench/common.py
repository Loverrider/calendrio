"""Shared helpers: repo paths, hashing, provenance, deterministic JSON output."""

from __future__ import annotations

import hashlib
import importlib.metadata as importlib_metadata
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np

PACKAGES = (
    "parted-bench",
    "numpy",
    "scipy",
    "pillow",
    "opencv-python-headless",
    "scikit-image",
    "mediapipe",
    "torch",
    "torchvision",
    "lpips",
    "jsonschema",
)


def repo_root() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / ".git").exists():
            return parent
    return here.parents[4]


def models_dir() -> Path:
    return repo_root() / "apps" / "web" / "public" / "parted"


def data_dir() -> Path | None:
    value = os.environ.get("PARTED_DATA_DIR")
    return Path(value) if value else None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_root()), *args],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip()


def git_info() -> dict[str, Any]:
    return {"commit": _git("rev-parse", "HEAD")}


def package_versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {"python": sys.version.split()[0]}
    for name in PACKAGES:
        try:
            versions[name] = importlib_metadata.version(name)
        except importlib_metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def to_jsonable(value: Any, ndigits: int = 6) -> Any:
    """Convert numpy types, round floats and map NaN/inf to None (stable, byte-identical output)."""
    if isinstance(value, dict):
        return {str(k): to_jsonable(v, ndigits) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v, ndigits) for v in value]
    if isinstance(value, np.ndarray):
        return to_jsonable(value.tolist(), ndigits)
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer, int)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        number = float(value)
        if not math.isfinite(number):
            return None
        rounded = round(number, ndigits)
        return 0.0 if rounded == 0 else rounded
    return value


def dumps(value: Any) -> str:
    return json.dumps(to_jsonable(value), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(dumps(value).encode("utf-8"))


def is_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


class BenchError(Exception):
    """A user-facing error (bad input, refused operation)."""


def ensure_image_output_allowed(path: Path, synthetic: bool) -> None:
    """Real subjects: image data (overlays, masks, crops) must never be written inside the repository."""
    if not synthetic and is_inside(path, repo_root()):
        raise BenchError(
            f"refused: '{path}' is inside the repository and the subject is REAL. "
            "Image data of real subjects must stay outside the repo (e.g. under PARTED_DATA_DIR); "
            "only numbers go to docs/validation."
        )
