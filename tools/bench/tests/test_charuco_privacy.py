from __future__ import annotations

import json

import pytest
from PIL import Image

from parted_bench.charuco import DICTIONARY_NAME, SPEC, detect, page_image, write_board
from parted_bench.cli import main
from parted_bench.common import BenchError, ensure_image_output_allowed, repo_root
from parted_bench.pipeline import run_subject


def test_charuco_board_is_a4_300dpi_and_detectable(tmp_path):
    out = write_board(tmp_path / "board.png")
    with Image.open(out) as image:
        assert image.size == (3508, 2480)  # A4 landscape at 300 dpi
        assert round(image.info["dpi"][0]) == 300
    assert SPEC["dictionary"] == DICTIONARY_NAME == "DICT_5X5_100"
    assert detect(page_image()) == 24  # (7-1) * (5-1) inner corners


def test_charuco_cli(tmp_path):
    assert main(["charuco", "--out", str(tmp_path / "b.png")]) == 0
    assert (tmp_path / "b.png").is_file()


def test_real_subject_images_cannot_be_written_inside_repo(tmp_path):
    inside = repo_root() / "docs" / "validation" / "debug"
    with pytest.raises(BenchError, match="REAL"):
        ensure_image_output_allowed(inside, synthetic=False)
    ensure_image_output_allowed(tmp_path / "debug", synthetic=False)  # outside the repo: allowed
    ensure_image_output_allowed(inside, synthetic=True)  # synthetic demo: allowed


def test_run_refuses_debug_images_in_repo_for_real_subject(subject_factory, tmp_path):
    from conftest import base_manifest

    manifest = base_manifest()
    manifest["synthetic"] = False
    folder = subject_factory(manifest)
    with pytest.raises(BenchError, match="REAL"):
        run_subject(folder, tmp_path / "renders", "fibres", tmp_path / "out", repo_root() / "docs" / "validation" / "dbg")


def test_real_subject_without_consent_cannot_run(subject_factory, tmp_path):
    from conftest import base_manifest

    manifest = base_manifest()
    manifest["synthetic"] = False
    manifest["consent"]["given"] = False
    with pytest.raises(BenchError, match="consent"):
        run_subject(subject_factory(manifest), tmp_path / "renders", "fibres", tmp_path / "out")


def test_result_json_contains_only_numbers_and_labels(tmp_path):
    from parted_bench.common import dumps

    text = dumps({"a": [1.23456789, float("nan")], "b": {"c": True}})
    assert json.loads(text) == {"a": [1.234568, None], "b": {"c": True}}
