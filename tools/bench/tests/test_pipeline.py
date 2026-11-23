"""End-to-end: the whole pipeline on the demo photos used as (perfect) renders."""

from __future__ import annotations

import hashlib
import json

import pytest
from conftest import DEMO_PHOTOS, copy_demo_subject
from PIL import Image, ImageEnhance, ImageFilter

from parted_bench.cli import main
from parted_bench.keys import NOT_COMPARABLE_REASON
from parted_bench.report import aggregate, load_subject_results, regenerate


def _make_renders(root, hair_state=None, run_level=False):
    folder = root / "fibres"
    folder.mkdir(parents=True)
    poses = []
    for role, yaw in (("front", 0), ("right", 90), ("left", -90)):
        Image.open(DEMO_PHOTOS / f"demo-{role}.webp").convert("RGB").save(folder / f"{role}.png")
        poses.append({"role": role, "file": f"{role}.png", "yawDeg": yaw, "pitchDeg": 0, "engine": "fibres"})
    # a validation-role render that is a blurred front, so that errors are non-zero
    Image.open(DEMO_PHOTOS / "demo-front.webp").convert("RGB").filter(ImageFilter.GaussianBlur(2)).save(
        folder / "three_quarter_left.png"
    )
    poses.append({"role": "three_quarter_left", "file": "three_quarter_left.png", "yawDeg": 45, "pitchDeg": 0})
    run = {}
    if hair_state:
        if run_level:
            run["hair_state"] = hair_state
        else:
            for pose in poses:
                pose["hair_state"] = hair_state
    (folder / "poses.json").write_text(json.dumps(poses), encoding="utf-8")
    (root / "run.json").write_text(json.dumps(run), encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def subject(tmp_path_factory):
    folder = tmp_path_factory.mktemp("subjects") / "e2e-subject"
    folder.mkdir()
    front = Image.open(DEMO_PHOTOS / "demo-front.webp").convert("RGB")
    front.save(folder / "q.png")  # same content as front.webp but different bytes: still "validation"
    ImageEnhance.Brightness(front).enhance(1.04).save(folder / "reshot.png")
    return copy_demo_subject(
        folder,
        [
            {"file": "q.png", "role": "three_quarter_left", "use": "validation", "nominal_yaw_deg": 45},
            {"file": "reshot.png", "role": "front_reshot", "use": "noise_floor", "nominal_yaw_deg": 0},
        ],
    )


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def runs(tmp_path_factory, subject):
    base = tmp_path_factory.mktemp("runs")
    renders = _make_renders(base / "renders")
    outs = {}
    for name in ("a", "b"):
        out = base / f"out_{name}"
        assert main(["run", "--subject", str(subject), "--renders", str(renders), "--engine", "fibres",
                     "--out", str(out)]) == 0
        outs[name] = out
    return outs


def _result(out):
    return json.loads((out / "subjects" / "e2e-subject.fibres.json").read_text(encoding="utf-8"))


def test_run_is_byte_identical_twice(runs):
    file_a = runs["a"] / "subjects" / "e2e-subject.fibres.json"
    file_b = runs["b"] / "subjects" / "e2e-subject.fibres.json"
    assert _digest(file_a) == _digest(file_b)
    assert _digest(runs["a"] / "report.json") == _digest(runs["b"] / "report.json")


def test_front_against_itself_is_perfect(runs):
    views = {v["id"]: v for v in _result(runs["a"])["views"]}
    front = views["front"]
    assert front["group"] == "construction"
    assert front["alignment"]["method"] == "landmarks-umeyama"
    assert front["alignment"]["similarity"]["scale"] == pytest.approx(1.0, abs=1e-6)
    for region in ("head", "hair", "face_skin"):
        assert front["regions"][region]["iou"] == pytest.approx(1.0)
        assert front["regions"][region]["boundary_f"] == pytest.approx(1.0)
    for region in ("head", "hair", "face_skin", "hairline"):
        assert front["regions"][region]["lpips"] == pytest.approx(0.0, abs=1e-4)
        assert front["regions"][region]["delta_e2000_mean"] == pytest.approx(0.0, abs=1e-3)
    assert front["regions"]["landmarks"]["landmark_err_px"] == pytest.approx(0.0, abs=1e-6)
    assert front["regions"]["hair"]["orientation_err_deg"] == pytest.approx(0.0, abs=1e-3)


def test_profile_views_fall_back_to_masks_and_stay_identity(runs):
    views = {v["id"]: v for v in _result(runs["a"])["views"]}
    for role in ("right", "left"):
        view = views[role]
        assert view["alignment"]["method"] == "head-mask-moments-iou"
        assert view["alignment"]["landmarks_allowed_for_view"] is False
        assert view["regions"]["head"]["iou"] == pytest.approx(1.0)


def test_groups_noise_floor_and_ratio(runs):
    result = _result(runs["a"])
    groups = {v["id"]: v["group"] for v in result["views"]}
    assert groups["three_quarter_left"] == "validation"
    assert groups["noise_floor-front_reshot"] == "noise_floor"
    assert {"front", "right", "left"} <= {k for k, g in groups.items() if g == "construction"}
    assert result["white_balance"]["applied"] is False and "flag" in result["white_balance"]
    ratio = result["ratio_validation_over_noise_floor"]
    assert ratio["face_skin"]["lpips"] > 0  # blurred validation render vs slightly brighter reshot
    assert result["render_hair_state"] == "middle_part_cut"
    assert result["provenance"]["models_sha256"]["segmenter.tflite"]
    assert result["provenance"]["git"]["commit"] is None or len(result["provenance"]["git"]["commit"]) == 40


def test_target_cut_hair_metrics_are_not_comparable(runs):
    result = _result(runs["a"])
    assert result["render_hair_state"] == "middle_part_cut"
    for view in result["views"]:
        regions = view["regions"]
        if view["group"] == "noise_floor":  # photo vs photo: hair is genuinely comparable
            assert all(regions[r]["comparable"] for r in regions)
            continue
        for name in ("head", "hair", "hairline"):
            assert regions[name]["comparable"] is False
            assert regions[name]["reason"] == NOT_COMPARABLE_REASON
        assert regions["face_skin"]["comparable"] is True
        assert regions["landmarks"]["comparable"] is True
        assert regions["face_skin"]["iou"] is not None  # silhouette IoU on face skin is the comparable one
    ratio = result["ratio_validation_over_noise_floor"]
    assert "hair" not in ratio and "hairline" not in ratio and "head" not in ratio

    report = aggregate(load_subject_results(runs["a"]))
    synthetic = report["aggregates"]["fibres"]["synthetic"]
    assert "hair" not in synthetic["comparable"]["construction"]
    assert "hair" in synthetic["not_comparable"]["construction"]
    assert "face_skin" in synthetic["comparable"]["construction"]
    md = (runs["a"] / "report.md").read_text(encoding="utf-8")
    assert "NON CONFRONTABILI" in md and "SINTETICO" in md and "Limiti" in md


@pytest.mark.parametrize("run_level", [False, True])
def test_current_hair_state_makes_hair_comparable(tmp_path, subject, run_level):
    renders = _make_renders(tmp_path / "renders", hair_state="current", run_level=run_level)
    out = tmp_path / "out"
    assert main(["run", "--subject", str(subject), "--renders", str(renders), "--engine", "fibres",
                 "--out", str(out)]) == 0
    result = _result(out)
    assert result["render_hair_state"] == "current"
    assert all(entry["comparable"] for v in result["views"] for entry in v["regions"].values())
    assert "hair" in result["ratio_validation_over_noise_floor"]
    report = aggregate(load_subject_results(out))
    assert "not_comparable" not in report["aggregates"]["fibres"]["synthetic"]
    assert "hair" in report["aggregates"]["fibres"]["synthetic"]["comparable"]["construction"]


def test_report_aggregates_all_subject_files(runs, tmp_path):
    out = tmp_path / "out"
    (out / "subjects").mkdir(parents=True)
    source = runs["a"] / "subjects" / "e2e-subject.fibres.json"
    other = json.loads(source.read_text(encoding="utf-8"))
    other["engine"] = "legacy"
    other["synthetic"] = False
    (out / "subjects" / "e2e-subject.fibres.json").write_bytes(source.read_bytes())
    (out / "subjects" / "e2e-subject.legacy.json").write_text(json.dumps(other), encoding="utf-8")
    regenerate(out)
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert {s["engine"] for s in report["subjects"]} == {"fibres", "legacy"}
    stats = report["aggregates"]["fibres"]["synthetic"]["comparable"]["construction"]["face_skin"]["iou"]
    assert set(stats) == {"mean", "median", "p95", "worst", "n"} and stats["n"] == 3
    assert "real" in report["aggregates"]["legacy"]


def test_missing_renders_fail_clearly(tmp_path, subject, capsys):
    assert main(["run", "--subject", str(subject), "--renders", str(tmp_path), "--engine", "fibres",
                 "--out", str(tmp_path / "o")]) == 2
    assert "not found" in capsys.readouterr().err
