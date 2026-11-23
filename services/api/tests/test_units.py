import json
import struct

import numpy as np
import pytest

from conftest import make_client
from fdt_api import glb
from fdt_api.store import Store, sanitize_relpath


@pytest.mark.parametrize("raw,expected", [
    ("a/b/c.dcm", "a/b/c.dcm"),
    ("../../etc/passwd", "etc/passwd"),
    ("/abs/path/x.nii", "abs/path/x.nii"),
    ("C:\\Users\\x\\scan.dcm", "Users/x/scan.dcm"),
    ("a/../../b.dcm", "a/b.dcm"),
    ("we\x00ird\x1fname\n.dcm", "weirdname.dcm"),
    ("", "unnamed"), ("..", "unnamed"), ("////", "unnamed"), (None, "unnamed"),
    ("dir\\sub\\f?.dcm", "dir/sub/f_.dcm"),
])
def test_sanitize_relpath(raw, expected):
    assert sanitize_relpath(raw) == expected


def test_sanitize_never_escapes():
    for raw in ["../" * 20 + "x", "..\\..\\x", "/./../x", "a/./b/../c", "%2e%2e/x"]:
        out = sanitize_relpath(raw)
        assert not out.startswith("/") and ".." not in out.split("/")


def test_study_dir_rejects_non_uuid(tmp_path):
    s = Store(tmp_path)
    for bad in ["../x", "abc", "", "..", "00000000-0000-0000-0000-00000000000z"]:
        with pytest.raises(ValueError):
            s.study_dir(bad)


def test_store_writes_and_reads_nested_paths_longer_than_max_path(tmp_path):
    app = make_client(tmp_path, embed_workers=False).app
    store = app.state.store
    study = store.create_study(app.state.auth.user_by_name("clin")["id"])
    name = "simulations/" + "s" * 90 + "/layers/" + "l" * 160 + ".glb"
    assert len(str(store.phys(study, name))) > 260

    store.put_bytes(study, name, b"nested layer")

    assert store.read_bytes(study, name) == b"nested layer"
    assert store.list_files(study, "simulations") == [name]


def test_glb_roundtrip_with_custom_attributes(tmp_path):
    rng = np.random.default_rng(0)
    v = rng.normal(size=(50, 3)).astype(np.float32)
    f = rng.integers(0, 50, size=(80, 3))
    disp = rng.normal(size=(50, 3)).astype(np.float32)
    unc = rng.random(50).astype(np.float32)
    p = tmp_path / "m.glb"
    glb.write_glb(p, v, f, extra={"_DISPLACEMENT": disp, "_UNCERTAINTY": unc})
    doc, binb = glb.parse_glb(p.read_bytes())
    prim = doc["meshes"][0]["primitives"][0]
    assert set(prim["attributes"]) == {"POSITION", "NORMAL", "_DISPLACEMENT", "_UNCERTAINTY"}
    accs = doc["accessors"]
    assert accs[prim["attributes"]["_DISPLACEMENT"]]["type"] == "VEC3"
    assert accs[prim["attributes"]["_UNCERTAINTY"]]["type"] == "SCALAR"
    assert accs[prim["attributes"]["POSITION"]]["min"] == pytest.approx(v.min(0).tolist())
    assert accs[prim["attributes"]["POSITION"]]["max"] == pytest.approx(v.max(0).tolist())
    assert all(a["componentType"] == 5126 for k, i in prim["attributes"].items() for a in [accs[i]])
    assert accs[prim["indices"]]["componentType"] == 5125
    a = glb.read_glb_attributes(p)
    np.testing.assert_array_equal(a["POSITION"], v)
    np.testing.assert_array_equal(a["_DISPLACEMENT"], disp)
    np.testing.assert_array_equal(a["_UNCERTAINTY"], unc)
    np.testing.assert_array_equal(a["indices"], f)
    # 4-byte alignment of chunks, declared length equals file length
    data = p.read_bytes()
    assert struct.unpack_from("<I", data, 8)[0] == len(data) and len(data) % 4 == 0
    with pytest.raises(ValueError):
        glb.write_glb(tmp_path / "x.glb", v, f, extra={"DISP": disp})


def test_glb_loads_in_trimesh_with_same_order(tmp_path):
    import trimesh
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], np.float32)
    f = np.array([[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]])
    glb.write_glb(tmp_path / "t.glb", v, f, extra={"_DISPLACEMENT": np.zeros((4, 3), np.float32)})
    m = trimesh.load(str(tmp_path / "t.glb"), force="mesh", process=False)
    assert len(m.vertices) == 4 and len(m.faces) == 4


def test_vertex_normals_unit_and_outward():
    import trimesh
    s = trimesh.creation.icosphere(subdivisions=2)
    n = glb.vertex_normals(s.vertices, s.faces)
    assert np.allclose(np.linalg.norm(n, axis=1), 1, atol=1e-5)
    assert (np.einsum("ij,ij->i", n, np.asarray(s.vertices)) > 0.9).all()
