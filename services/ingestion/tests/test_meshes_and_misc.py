import json
import os
import tarfile
import zipfile

import numpy as np
import pytest

from fdt_ingestion import archives, ingest_paths
from fdt_ingestion.synthetic import (make_head_phantom, make_icosphere, make_tet_cube, write_dicom_series,
                                     write_dicom_seg, write_glb_scene, write_mesh, write_nifti, write_tet_mesh,
                                     write_vtp)

from ingest_helpers import codes


def _canon(v):
    v = np.round(np.asarray(v, float), 5)
    return v[np.lexsort(v.T[::-1])]


def _signed_volume(v, f):
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)


SPHERE = make_icosphere(30.0, 2, center=(5.0, -3.0, 12.0))


@pytest.mark.parametrize("ext", [".stl", ".obj", ".ply", ".glb", ".vtk", ".vtu", ".msh", ".vtp"])
def test_surface_mesh_roundtrip(ext, tmp_path):
    v, f = SPHERE
    p = tmp_path / f"sphere{ext}"
    if ext == ".vtp":
        write_vtp(v, f, p)
    else:
        write_mesh(v, f, p)
    r = ingest_paths([p], tmp_path / "w")
    assert len(r.meshes) == 1, r.issues
    m = next(iter(r.meshes.values()))
    assert np.abs(_canon(m.vertices) - _canon(v)).max() < 2e-4, ext
    assert m.faces.shape == f.shape and m.cells_tet is None
    assert _signed_volume(m.vertices, m.faces) == pytest.approx(_signed_volume(v, f), rel=1e-4)
    # bbox in mm preserved
    assert np.allclose(m.vertices.min(0), v.min(0), atol=1e-3) and np.allclose(m.vertices.max(0), v.max(0), atol=1e-3)
    s = r.sources[0]
    assert s.kind.value == "SURFACE_MESH" and len(s.sha256) == 64
    assert {"MESH_FRAME_ASSUMED", "MESH_UNIT_ASSUMED"} <= set(codes(r, "WARNING"))
    assert not codes(r, "ERROR")


def test_point_data_vtk(tmp_path):
    v, f = SPHERE
    write_mesh(v, f, tmp_path / "s.vtk", point_data={"temp": v[:, 0].copy()})
    r = ingest_paths([tmp_path / "s.vtk"], tmp_path / "w")
    m = next(iter(r.meshes.values()))
    assert np.allclose(m.point_data["temp"], v[:, 0])


@pytest.mark.parametrize("ext", [".vtu", ".msh", ".vtk"])
def test_tet_mesh_roundtrip(ext, tmp_path):
    nodes, tets = make_tet_cube(20.0, 2)
    write_tet_mesh(nodes, tets, tmp_path / f"t{ext}", cell_data={"region": np.arange(len(tets)) % 3})
    r = ingest_paths([tmp_path / f"t{ext}"], tmp_path / "w")
    m = next(iter(r.meshes.values()))
    assert m.cells_tet.shape == tets.shape and m.faces is None
    assert np.allclose(m.vertices, nodes)
    assert np.array_equal(m.cells_tet, tets)
    assert r.sources[0].kind.value == "TET_MESH"
    if ext != ".msh":
        assert np.array_equal(m.cell_data["tetra"]["region"].ravel(), np.arange(len(tets)) % 3)


def test_glb_multi_geometry_with_node_transform(tmp_path):
    import trimesh
    v1, f1 = make_icosphere(10.0, 1)
    v2, f2 = make_icosphere(5.0, 1)
    sc = trimesh.Scene()
    sc.add_geometry(trimesh.Trimesh(v1, f1, process=False), node_name="head", geom_name="g1")
    T = trimesh.transformations.translation_matrix([100.0, 0, 0])
    sc.add_geometry(trimesh.Trimesh(v2, f2, process=False), node_name="chin", geom_name="g2", transform=T)
    sc.export(str(tmp_path / "scene.glb"))
    r = ingest_paths([tmp_path / "scene.glb"], tmp_path / "w")
    assert len(r.meshes) == 2
    by = {m.name: m for m in r.meshes.values()}
    assert set(by) == {"head", "chin"}
    assert np.allclose(by["chin"].vertices.mean(0), [100, 0, 0], atol=1e-3)
    assert np.allclose(by["head"].vertices.mean(0), [0, 0, 0], atol=1e-3)
    names = sorted(s.filename for s in r.sources)
    assert names == ["scene.glb#chin", "scene.glb#head"]


def test_mesh_unit_suspect_and_no_rescale(tmp_path):
    v, f = make_icosphere(0.1, 1)  # 0.2 m wide
    write_mesh(v, f, tmp_path / "m.stl")
    r = ingest_paths([tmp_path / "m.stl"], tmp_path / "w")
    assert "MESH_UNIT_SUSPECT" in codes(r, "WARNING")
    m = next(iter(r.meshes.values()))
    assert m.vertices.max() < 0.11  # NOT rescaled
    v, f = make_icosphere(15.0, 1)  # 30 cm-ish
    write_mesh(v, f, tmp_path / "c.stl")
    r = ingest_paths([tmp_path / "c.stl"], tmp_path / "w2")
    assert "MESH_UNIT_SUSPECT" in codes(r, "WARNING")
    v, f = make_icosphere(90.0, 1)
    write_mesh(v, f, tmp_path / "ok.stl")
    r = ingest_paths([tmp_path / "ok.stl"], tmp_path / "w3")
    assert "MESH_UNIT_SUSPECT" not in codes(r)


def test_sidecar_unit_frame_applied_to_mesh(tmp_path):
    v, f = make_icosphere(0.1, 1)
    write_mesh(v, f, tmp_path / "skin.stl")
    (tmp_path / "sc.json").write_text(json.dumps({"fdt_sidecar": 1, "files": {"skin.stl": {
        "structure": "skin", "anatomical_class": "SOFT_TISSUE", "frame": "RAS", "unit": "m",
        "acquisition_method": "SURFACE_SCAN", "data_status": "MEASURED"}}}))
    r = ingest_paths([tmp_path / "skin.stl", tmp_path / "sc.json"], tmp_path / "w")
    m = next(iter(r.meshes.values()))
    assert m.vertices.max() == pytest.approx(100.0, abs=0.01)  # converted to mm
    assert m.unit_scale_applied == 1000.0
    s = [x for x in r.sources if x.format.value == "STL"][0]
    assert s.unit_declared == "m" and s.frame_declared == "RAS"
    assert s.metadata["unit_converted_from"] == "m" and s.metadata["scale_to_mm"] == 1000.0
    assert m.declared["structure"] == "skin" and m.declared["data_status"] == "MEASURED"
    assert not {"MESH_UNIT_ASSUMED", "MESH_FRAME_ASSUMED", "MESH_UNIT_SUSPECT"} & set(codes(r))


def test_mesh_validation_errors(tmp_path):
    import meshio
    pts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0.0]])
    meshio.write(str(tmp_path / "bad.vtk"), meshio.Mesh(pts, [("triangle", np.array([[0, 1, 99]]))]), file_format="vtk")
    r = ingest_paths([tmp_path / "bad.vtk"], tmp_path / "w")
    assert "INDEX_OUT_OF_RANGE" in codes(r, "ERROR") and not r.meshes
    meshio.write(str(tmp_path / "nan.vtk"), meshio.Mesh(np.array([[np.nan, 0, 0], [1, 0, 0], [0, 1, 0.0]]),
                 [("triangle", np.array([[0, 1, 2]]))]), file_format="vtk")
    r = ingest_paths([tmp_path / "nan.vtk"], tmp_path / "w2")
    assert "NONFINITE_COORDINATES" in codes(r, "ERROR")
    (tmp_path / "empty.obj").write_text("# nothing\n")
    r = ingest_paths([tmp_path / "empty.obj"], tmp_path / "w3")
    assert codes(r, "ERROR") and not r.meshes
    (tmp_path / "deg.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nv 2 0 0\nf 1 2 3\nf 1 2 4\nf 1 1 2\n")
    r = ingest_paths([tmp_path / "deg.obj"], tmp_path / "w4")
    assert "DEGENERATE_FACES" in codes(r, "WARNING")
    assert r.sources[0].metadata["degenerate_faces"] == 2


# ----------------------------------------------------------------------------- SEG


def test_dicom_seg_roundtrip(tmp_path):
    vol, lab, geom = make_head_phantom((40, 48, 40), (3.0, 3.0, 3.0), seed=5)
    files = write_dicom_series(vol, geom, tmp_path / "ct")
    write_dicom_seg(lab, geom, files, tmp_path / "seg" / "seg.dcm", {1: "soft tissue", 2: "skull", 3: "mandible"})
    r = ingest_paths([tmp_path / "seg" / "seg.dcm"], tmp_path / "w")
    assert not codes(r, "ERROR"), r.issues
    s = r.sources[0]
    assert s.format.value == "DICOM_SEG" and s.kind.value == "LABEL_VOLUME"
    v = next(iter(r.volumes.values()))
    assert v.is_label and v.label_names == {1: "soft tissue", 2: "skull", 3: "mandible"}
    # SEG grid may omit empty leading/trailing slices: locate it on the source grid through its origin
    k0 = int(round((v.origin[2] - geom.origin[2]) / geom.spacing[2]))
    assert abs(v.origin[2] - (geom.origin[2] + k0 * geom.spacing[2])) < 1e-3
    assert np.allclose(v.origin[:2], geom.origin[:2], atol=1e-3)
    assert np.allclose(v.spacing, geom.spacing, atol=1e-4) and np.allclose(v.direction, np.eye(3), atol=1e-5)
    assert np.array_equal(v.array, lab[k0:k0 + v.array.shape[0]])
    assert np.count_nonzero(lab[:k0]) == 0 and np.count_nonzero(lab[k0 + v.array.shape[0]:]) == 0


def test_dicom_seg_rotated_and_with_ct_in_same_folder(tmp_path):
    from fdt_ingestion.synthetic import rotation_direction
    import dataclasses
    vol, lab, geom = make_head_phantom((24, 32, 24), (3.0, 3.0, 3.0), seed=6)
    g = dataclasses.replace(geom, direction=rotation_direction(20, 8, 0))
    files = write_dicom_series(vol, g, tmp_path / "x" / "ct")
    write_dicom_seg(lab, g, files, tmp_path / "x" / "seg.dcm", {1: "a", 3: "b"})
    r = ingest_paths([tmp_path / "x"], tmp_path / "w")
    kinds = sorted(s.kind.value for s in r.sources)
    assert kinds == ["LABEL_VOLUME", "VOLUME"]
    seg = [v for v in r.volumes.values() if v.is_label][0]
    ct = [v for v in r.volumes.values() if not v.is_label][0]
    assert np.allclose(seg.direction, ct.direction, atol=1e-4)
    assert seg.label_names == {1: "a", 2: "b"}  # segment numbers, not source label ids


def test_dicom_seg_unreliable_geometry_is_error(tmp_path):
    import pydicom
    vol, lab, geom = make_head_phantom((24, 32, 24), (3.0, 3.0, 3.0), seed=6)
    files = write_dicom_series(vol, geom, tmp_path / "ct")
    p = write_dicom_seg(lab, geom, files, tmp_path / "seg.dcm", {1: "a", 2: "b"})
    ds = pydicom.dcmread(p)
    del ds.PerFrameFunctionalGroupsSequence[0].PlanePositionSequence
    ds.save_as(p)
    r = ingest_paths([p], tmp_path / "w")
    assert "SEG_GEOMETRY_UNRELIABLE" in codes(r, "ERROR") and not r.volumes


# ----------------------------------------------------------------------------- robustness


def test_corrupt_and_unsupported_files_never_raise(tmp_path):
    d = tmp_path / "bad"
    d.mkdir()
    rng = np.random.default_rng(0)
    (d / "c.nii.gz").write_bytes(b"\x1f\x8b" + rng.bytes(200))
    (d / "t.nii").write_bytes(rng.bytes(500))
    (d / "x.stl").write_bytes(rng.bytes(300))
    (d / "x.glb").write_bytes(b"glTF" + rng.bytes(100))
    (d / "x.nrrd").write_bytes(b"NRRD0004\nbroken")
    (d / "x.mha").write_bytes(b"ObjectType = Image\n")
    (d / "x.dcm").write_bytes(rng.bytes(300))
    (d / "x.json").write_text("{not json")
    (d / "x.xyz").write_bytes(b"???")
    (d / "empty.nii").write_bytes(b"")
    (d / "x.zip").write_bytes(b"PK\x03\x04garbage")
    r = ingest_paths([d, tmp_path / "does_not_exist.nii"], tmp_path / "w")
    errs = codes(r, "ERROR")
    assert len(errs) >= 10
    assert not r.volumes and not r.meshes
    assert "UNSUPPORTED_FORMAT" in errs and "PARSE_ERROR" in errs


def test_truncated_dicom_does_not_stop_others(phantom, tmp_path):
    vol, lab, geom = phantom
    files = write_dicom_series(vol, geom, tmp_path / "d")
    data = files[3].read_bytes()
    files[3].write_bytes(data[:300])
    write_nifti(vol, geom, tmp_path / "ok.nii.gz")
    r = ingest_paths([tmp_path / "d", tmp_path / "ok.nii.gz"], tmp_path / "w")
    assert codes(r, "ERROR")
    assert any(v.array.shape == vol.shape for v in r.volumes.values())  # NIfTI still loaded


# ----------------------------------------------------------------------------- archives


def test_zip_with_mixed_modalities(phantom, tmp_path):
    vol, lab, geom = phantom
    src = tmp_path / "src"
    write_dicom_series(vol, geom, src / "ct")
    write_nifti(lab, geom, src / "mand_seg.nii.gz")
    v, f = make_icosphere(40.0, 1)
    write_mesh(v, f, src / "surf.stl")
    write_tet_mesh(*make_tet_cube(10.0, 1), src / "tet.vtu")
    (src / "meta.json").write_text(json.dumps({"fdt_sidecar": 1, "files": {"surf.stl": {"frame": "LPS", "unit": "mm"}}}))
    zp = tmp_path / "study.zip"
    with zipfile.ZipFile(zp, "w") as z:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(src).as_posix())
    r = ingest_paths([zp], tmp_path / "w")
    assert not codes(r, "ERROR"), r.issues
    fmts = sorted(s.format.value for s in r.sources)
    assert fmts.count("ARCHIVE") == 1 and "DICOM" in fmts and "NIFTI" in fmts and "STL" in fmts and "VTK" in fmts and "JSON" in fmts
    arc = [s for s in r.sources if s.format.value == "ARCHIVE"][0]
    assert len(arc.member_files) == 48 + 4
    assert len(r.volumes) == 2 and len(r.meshes) == 2
    assert sum(v.is_label for v in r.volumes.values()) == 1
    stl = [s for s in r.sources if s.format.value == "STL"][0]
    assert stl.frame_declared == "LPS" and stl.unit_declared == "mm"
    # extracted inside workdir only
    for s in (tmp_path / "w").rglob("*.dcm"):
        assert str(tmp_path / "w") in str(s)


def test_tar_gz_archive(phantom, tmp_path):
    vol, lab, geom = phantom
    src = tmp_path / "src"
    write_nifti(vol, geom, src / "ct.nii.gz")
    with tarfile.open(tmp_path / "s.tar.gz", "w:gz") as t:
        t.add(src / "ct.nii.gz", arcname="ct.nii.gz")
    r = ingest_paths([tmp_path / "s.tar.gz"], tmp_path / "w")
    assert len(r.volumes) == 1 and not codes(r, "ERROR")


def test_zip_slip_rejected(tmp_path):
    zp = tmp_path / "evil.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("../../escaped.txt", "pwned")
        z.writestr("ok.json", "{}")
    work = tmp_path / "deep" / "w"
    r = ingest_paths([zp], work)
    assert "UNSAFE_ARCHIVE" in codes(r, "ERROR")
    assert not (tmp_path / "escaped.txt").exists() and not (tmp_path / "deep" / "escaped.txt").exists()
    assert not list(work.rglob("ok.json"))  # nothing extracted at all


def test_absolute_path_and_symlink_rejected(tmp_path):
    zp = tmp_path / "abs.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("/etc/evil.txt", "x")
    r = ingest_paths([zp], tmp_path / "w")
    assert "UNSAFE_ARCHIVE" in codes(r, "ERROR")
    tp = tmp_path / "link.tar"
    with tarfile.open(tp, "w") as t:
        ti = tarfile.TarInfo("link")
        ti.type = tarfile.SYMTYPE
        ti.linkname = "/etc/passwd"
        t.addfile(ti)
    r = ingest_paths([tp], tmp_path / "w2")
    assert "UNSAFE_ARCHIVE" in codes(r, "ERROR")
    zl = tmp_path / "zlink.zip"
    with zipfile.ZipFile(zl, "w") as z:
        zi = zipfile.ZipInfo("lnk")
        zi.create_system = 3
        zi.external_attr = (0o120777) << 16
        z.writestr(zi, "/etc/passwd")
    r = ingest_paths([zl], tmp_path / "w3")
    assert "UNSAFE_ARCHIVE" in codes(r, "ERROR")


def test_archive_limits(tmp_path, monkeypatch):
    zp = tmp_path / "many.zip"
    with zipfile.ZipFile(zp, "w") as z:
        for i in range(30):
            z.writestr(f"f{i}.json", "{}")
    monkeypatch.setattr(archives, "MAX_MEMBERS", 10)
    r = ingest_paths([zp], tmp_path / "w")
    assert "ARCHIVE_TOO_LARGE" in codes(r, "ERROR")
    monkeypatch.setattr(archives, "MAX_MEMBERS", 20000)
    monkeypatch.setattr(archives, "MAX_UNCOMPRESSED_BYTES", 1000)
    zp2 = tmp_path / "big.zip"
    with zipfile.ZipFile(zp2, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.bin", b"\0" * 100000)
    r = ingest_paths([zp2], tmp_path / "w2")
    assert "ARCHIVE_TOO_LARGE" in codes(r, "ERROR")


def test_no_phi_in_any_source_json(phantom, tmp_path):
    from fdt_ingestion.synthetic import FAKE_PHI
    vol, lab, geom = phantom
    write_dicom_series(vol, geom, tmp_path / "d")
    r = ingest_paths([tmp_path / "d"], tmp_path / "w")
    blob = json.dumps([json.loads(s.model_dump_json()) for s in r.sources])
    blob = blob.replace("PHANTOM", "")  # the SYNTHETIC-flag evidence names the keyword; 'PHAN-TOM' is not the operator
    for k in ("PatientName", "PatientID", "PatientBirthDate", "InstitutionName", "ReferringPhysicianName",
              "PerformingPhysicianName", "OperatorsName"):
        for tok in FAKE_PHI[k].split("^"):
            assert tok not in blob
