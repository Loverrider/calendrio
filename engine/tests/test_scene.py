import copy
import json

import pytest
from jsonschema import Draft202012Validator
from scene_factory import camera_spec, make_scene, rewrite_scene_json, sphere_spec

from parted_engine import cli
from parted_engine.scene import SceneError, is_safe_relpath, load_scene, load_schema


@pytest.fixture(scope="module")
def pristine(tmp_path_factory):
    return make_scene(tmp_path_factory.mktemp("scene"), [sphere_spec("head")], [camera_spec()])


@pytest.fixture
def scene_dir(pristine, tmp_path):
    import shutil

    dst = tmp_path / "scene"
    shutil.copytree(pristine, dst)
    return dst


def test_schema_is_a_valid_json_schema():
    Draft202012Validator.check_schema(load_schema())


def test_minimal_generated_scene_validates(scene_dir, capsys):
    scene = load_scene(scene_dir)
    assert scene.data["hair"]["curve_count"] == 2
    assert not scene.warnings
    assert cli.main(["validate", str(scene_dir)]) == 0
    assert "OK: parted-scene/1" in capsys.readouterr().out
    assert load_scene(scene_dir / "scene.json").root == scene_dir  # also accepts the scene.json path


def test_sha256_mismatch_is_rejected(scene_dir, capsys):
    tex = scene_dir / "skin_head.png"
    data = bytearray(tex.read_bytes())
    data[-5] ^= 0xFF  # same size, different content
    tex.write_bytes(bytes(data))
    with pytest.raises(SceneError, match="sha256 mismatch"):
        load_scene(scene_dir)
    assert cli.main(["validate", str(scene_dir)]) == 1
    assert "sha256 mismatch" in capsys.readouterr().err


def test_size_mismatch_and_missing_file_are_rejected(scene_dir):
    (scene_dir / "skin_head.png").write_bytes(b"short")
    with pytest.raises(SceneError, match="size 5 != declared"):
        load_scene(scene_dir)
    (scene_dir / "skin_head.png").unlink()
    with pytest.raises(SceneError, match="file missing"):
        load_scene(scene_dir)


@pytest.mark.parametrize(
    "bad", ["../evil.png", "/etc/passwd", "C:/Windows/x.png", "a/../../b.png", "a\\b.png", "./a.png", "a//b.png", ""]
)
def test_unsafe_paths_are_rejected(scene_dir, bad):
    assert not is_safe_relpath(bad)
    rewrite_scene_json(scene_dir, lambda d: d["files"][0].update(path=bad))
    with pytest.raises(SceneError):
        load_scene(scene_dir)


def test_unsafe_node_texture_path_is_rejected(scene_dir):
    rewrite_scene_json(scene_dir, lambda d: d["nodes"][0].update(texture="../outside.png"))
    with pytest.raises(SceneError, match="unsafe path"):
        load_scene(scene_dir)


def test_texture_must_be_listed(scene_dir):
    rewrite_scene_json(scene_dir, lambda d: d["nodes"][0].update(texture="other.png"))
    with pytest.raises(SceneError, match="not listed"):
        load_scene(scene_dir)


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda d: d.pop("cameras"), "cameras"),
        (lambda d: d.update(schema="parted-scene/2"), "schema"),
        (lambda d: d["cameras"][0].update(fov_y_deg=200), "fov_y_deg"),
        (lambda d: d["cameras"][0].update(width=0), "width"),
        (lambda d: d["cameras"][0].update(name="Bad Name"), "name"),
        (lambda d: d["materials"]["hair"].pop("color_linear"), "color_linear"),
        (lambda d: d.update(surprise=1), "surprise"),
        (lambda d: d["lights"].append({"type": "point"}), "lights"),
    ],
)
def test_schema_violations_are_reported(scene_dir, mutate, message):
    rewrite_scene_json(scene_dir, mutate)
    with pytest.raises(SceneError, match=message):
        load_scene(scene_dir)


def test_semantic_checks(scene_dir):
    rewrite_scene_json(scene_dir, lambda d: d["cameras"].append(copy.deepcopy(d["cameras"][0])))
    with pytest.raises(SceneError, match="duplicate camera"):
        load_scene(scene_dir)


def test_near_not_below_far(scene_dir):
    rewrite_scene_json(scene_dir, lambda d: d["cameras"][0].update(near=10, far=1))
    with pytest.raises(SceneError, match="near >= far"):
        load_scene(scene_dir)


def test_hair_counts_must_match_groom_bin(scene_dir):
    rewrite_scene_json(scene_dir, lambda d: d["hair"].update(curve_count=3))
    with pytest.raises(SceneError, match="hair counts"):
        load_scene(scene_dir)


def test_corrupt_groom_with_valid_hash_is_rejected(scene_dir):
    import hashlib

    bad = b"XXXX" + (scene_dir / "groom.bin").read_bytes()[4:]
    (scene_dir / "groom.bin").write_bytes(bad)

    def fix(d):
        f = next(f for f in d["files"] if f["path"] == "groom.bin")
        f["sha256"] = hashlib.sha256(bad).hexdigest()

    rewrite_scene_json(scene_dir, fix)
    with pytest.raises(SceneError, match="magic"):
        load_scene(scene_dir)


def test_invalid_json_and_missing_scene(tmp_path):
    (tmp_path / "scene.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(SceneError, match="not valid JSON"):
        load_scene(tmp_path)
    with pytest.raises(SceneError, match="not found"):
        load_scene(tmp_path / "nope")


def test_unlisted_file_is_a_warning(scene_dir):
    (scene_dir / "extra.txt").write_text("x")
    scene = load_scene(scene_dir)
    assert any("extra.txt" in w for w in scene.warnings)
    json.loads((scene_dir / "scene.json").read_text())  # untouched
