"""Subject manifest (parted-subject/1): schema check, file/sha256 check, consistency rules."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from PIL import Image

from .common import BenchError, data_dir, sha256_file

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schema" / "parted-subject-1.schema.json"
REQUIRED_CONSTRUCTION_ROLES = ("front", "right", "left")


@dataclass
class ValidationResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    filled: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors


def resolve_subject_dir(arg: str) -> Path:
    path = Path(arg)
    if path.is_dir():
        return path
    root = data_dir()
    if root is not None and (root / "subjects" / arg).is_dir():
        return root / "subjects" / arg
    raise BenchError(f"subject directory not found: {arg}")


def load_manifest(subject_dir: Path) -> dict[str, Any]:
    path = subject_dir / "manifest.json"
    if not path.is_file():
        raise BenchError(f"manifest.json not found in {subject_dir}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BenchError(f"manifest.json is not valid JSON: {exc}") from exc


def photo_path(subject_dir: Path, photo: dict[str, Any]) -> Path:
    return (subject_dir / photo["file"]).resolve()


def schema_errors(manifest: Any) -> list[str]:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    errors = []
    for err in sorted(validator.iter_errors(manifest), key=lambda e: [str(p) for p in e.absolute_path]):
        location = "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in err.absolute_path)
        errors.append(f"schema: {location.lstrip('.') or '<root>'}: {err.message}")
    return errors


def validate_subject(subject_dir: Path, fill_sha: bool = False) -> ValidationResult:
    result = ValidationResult()
    try:
        manifest = load_manifest(subject_dir)
    except BenchError as exc:
        result.errors.append(str(exc))
        return result

    result.errors.extend(schema_errors(manifest))
    if result.errors:
        return result

    if manifest["subject_id"] != subject_dir.resolve().name:
        result.warnings.append(
            f"subject_id '{manifest['subject_id']}' differs from the folder name '{subject_dir.resolve().name}'"
        )

    changed = False
    real_paths: list[tuple[int, Path, str | None]] = []
    for index, photo in enumerate(manifest["photos"]):
        label = f"photos[{index}] ({photo['role']}, {photo['file']})"
        path = photo_path(subject_dir, photo)
        if not path.is_file():
            result.errors.append(f"{label}: file not found: {path}")
            continue
        try:
            with Image.open(path) as image:
                image.verify()
        except Exception as exc:  # noqa: BLE001 - any decoder failure is a user-facing error
            hint = " (HEIC/HEIF is not supported: export as JPEG)" if path.suffix.lower() in (".heic", ".heif") else ""
            result.errors.append(f"{label}: unreadable image{hint}: {exc}")
            continue
        actual = sha256_file(path)
        declared = photo.get("sha256")
        if declared is None:
            if fill_sha:
                photo["sha256"] = actual
                result.filled += 1
                changed = True
            else:
                result.warnings.append(f"{label}: no sha256 in manifest (use --fill-sha)")
        elif declared != actual:
            result.errors.append(f"{label}: sha256 mismatch (manifest {declared[:12]}..., actual {actual[:12]}...)")
        real_paths.append((index, path, actual))

    if fill_sha and changed:
        (subject_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    photos = manifest["photos"]
    for role in REQUIRED_CONSTRUCTION_ROLES:
        count = sum(1 for p in photos if p["role"] == role and p["use"] == "construction")
        if count != 1:
            result.errors.append(f"rule: expected exactly one construction photo with role '{role}', found {count}")

    if not manifest["synthetic"] and manifest["consent"]["given"] is not True:
        result.errors.append("rule: a real (non-synthetic) subject requires consent.given = true")

    construction = {(path, sha) for i, path, sha in real_paths if photos[i]["use"] == "construction"}
    construction_paths = {p for p, _ in construction}
    construction_shas = {s for _, s in construction}
    for i, path, sha in real_paths:
        photo = photos[i]
        if photo["use"] == "validation" and (path in construction_paths or sha in construction_shas):
            result.errors.append(
                f"rule: photos[{i}] ({photo['role']}, {photo['file']}) is a validation photo but is also "
                "used for construction (same file or identical content)"
            )
    return result
