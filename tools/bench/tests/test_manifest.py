from __future__ import annotations

import copy
import json
import shutil

import pytest
from conftest import DEMO_DIR, base_manifest, tiny_png

from parted_bench.cli import main
from parted_bench.common import sha256_file
from parted_bench.manifest import schema_errors, validate_subject


def test_demo_subject_is_valid():
    result = validate_subject(DEMO_DIR)
    assert result.ok, result.errors
    assert result.warnings == []
    manifest = json.loads((DEMO_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["synthetic"] is True
    assert all(len(p["sha256"]) == 64 for p in manifest["photos"])


def test_good_manifest_passes(subject_factory):
    result = validate_subject(subject_factory())
    assert result.ok, result.errors


@pytest.mark.parametrize(
    "mutate, fragment",
    [
        (lambda m: m.__setitem__("subject_id", "Bad ID"), "subject_id"),
        (lambda m: m.__setitem__("schema", "parted-subject/2"), "schema"),
        (lambda m: m["photos"][0].__setitem__("role", "profile"), "role"),
        (lambda m: m["photos"][0].__setitem__("use", "training"), "use"),
        (lambda m: m["consent"].__setitem__("date", "23/11/2026"), "date"),
        (lambda m: m["consent"].__setitem__("given", "yes"), "given"),
        (lambda m: m.__setitem__("scale_reference", "ruler"), "scale_reference"),
        (lambda m: m["photos"][0].__setitem__("sha256", "abc"), "sha256"),
        (lambda m: m.__setitem__("extra", 1), "extra"),
        (lambda m: m.pop("photos"), "photos"),
    ],
)
def test_schema_rejects_bad_manifests(mutate, fragment):
    manifest = base_manifest()
    mutate(manifest)
    errors = schema_errors(manifest)
    assert errors and any(fragment in e for e in errors), errors


def test_missing_file_is_reported(subject_factory):
    folder = subject_factory()
    (folder / "right.png").unlink()
    result = validate_subject(folder)
    assert not result.ok
    assert any("file not found" in e and "right" in e for e in result.errors)


def test_sha256_mismatch_and_fill(subject_factory):
    manifest = base_manifest()
    folder = subject_factory(manifest)
    front = folder / "front.png"
    manifest["photos"][0]["sha256"] = "0" * 64
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    result = validate_subject(folder)
    assert any("sha256 mismatch" in e for e in result.errors)

    del manifest["photos"][0]["sha256"]
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    result = validate_subject(folder, fill_sha=True)
    assert result.ok and result.filled == 3
    written = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert written["photos"][0]["sha256"] == sha256_file(front)
    assert validate_subject(folder).ok


@pytest.mark.parametrize("role", ["front", "right", "left"])
def test_requires_one_construction_photo_per_role(subject_factory, role):
    manifest = base_manifest()
    manifest["photos"] = [p for p in manifest["photos"] if p["role"] != role]
    result = validate_subject(subject_factory(manifest))
    assert any(f"'{role}'" in e and "found 0" in e for e in result.errors)


def test_rejects_two_construction_fronts(subject_factory):
    manifest = base_manifest()
    manifest["photos"].append({"file": "front2.png", "role": "front", "use": "construction"})
    result = validate_subject(subject_factory(manifest))
    assert any("'front'" in e and "found 2" in e for e in result.errors)


def test_real_subject_requires_consent(subject_factory):
    manifest = base_manifest()
    manifest["synthetic"] = False
    manifest["consent"]["given"] = False
    result = validate_subject(subject_factory(manifest))
    assert any("consent.given" in e for e in result.errors)
    manifest["consent"]["given"] = True
    assert validate_subject(subject_factory(manifest)).ok


def test_synthetic_subject_does_not_need_consent(subject_factory):
    manifest = base_manifest()
    manifest["consent"]["given"] = False
    assert validate_subject(subject_factory(manifest)).ok


def test_validation_photo_cannot_also_be_construction(subject_factory):
    manifest = base_manifest()
    manifest["photos"].append({"file": "front.png", "role": "three_quarter_left", "use": "validation"})
    result = validate_subject(subject_factory(manifest))
    assert any("also used for construction" in e for e in result.errors)


def test_validation_photo_with_identical_content_is_rejected(subject_factory):
    manifest = base_manifest()
    folder = subject_factory(manifest)
    shutil.copy(folder / "front.png", folder / "copy.png")
    manifest["photos"].append({"file": "copy.png", "role": "back", "use": "validation"})
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    result = validate_subject(folder)
    assert any("identical content" in e for e in result.errors)


def test_distinct_validation_photo_passes(subject_factory):
    manifest = base_manifest()
    folder = subject_factory(manifest)
    tiny_png(folder / "q.png", color=(1, 2, 3))
    manifest["photos"].append({"file": "q.png", "role": "three_quarter_left", "use": "validation"})
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert validate_subject(folder).ok


def test_unreadable_image_is_reported(subject_factory):
    folder = subject_factory()
    (folder / "left.png").write_bytes(b"not an image")
    result = validate_subject(folder)
    assert any("unreadable image" in e for e in result.errors)


def test_cli_exit_codes(subject_factory, capsys):
    assert main(["validate", str(subject_factory())]) == 0
    bad = copy.deepcopy(base_manifest())
    bad["subject_id"] = "X"
    assert main(["validate", str(subject_factory(bad, name="bad-subject"))]) == 1
    assert "INVALID" in capsys.readouterr().err
    assert main(["validate", str(DEMO_DIR)]) == 0
