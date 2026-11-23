"""Synthetic / phantom input must be flagged on every source (machine-readable, with evidence) and in the QC."""
import json
import shutil

import pydicom
import pytest

from fdt_ingestion import ingest_paths
from fdt_ingestion.synthetic import (make_head_phantom, make_icosphere, write_dicom_seg, write_dicom_series,
                                     write_mesh, write_nifti)
from fdt_ingestion.synthetic_face import make_face_phantom
from ingest_helpers import codes


def synthetic_issues(res):
    return [i for i in res.issues if i.code == "SYNTHETIC_DATA"]


@pytest.fixture(scope="module")
def face():
    return make_face_phantom(spacing=(4, 4, 4), supersample=2, seed=1)


def test_face_phantom_every_source_flagged_with_qc_warning(face, tmp_path):
    face.write(tmp_path / "in")  # NIfTI image + labels + sidecar + landmarks JSON + DICOM zip
    res = ingest_paths([tmp_path / "in"], tmp_path / "work")
    assert res.sources
    for s in res.sources:
        assert s.synthetic and s.synthetic_evidence, s.filename
        assert any("declares synthetic data" in e for e in s.synthetic_evidence), (s.filename, s.synthetic_evidence)
    flagged = {i.source_id for i in synthetic_issues(res)}
    assert flagged == {s.id for s in res.sources}
    assert all(i.severity.value == "WARNING" and "not patient measurements" in i.message for i in synthetic_issues(res))
    assert {"NIFTI", "DICOM", "JSON"} <= {s.format.value for s in res.sources}


def test_phantom_nifti_without_sidecar_is_flagged_by_descrip(face, tmp_path):
    paths = face.write(tmp_path / "full", dicom_zip=False)
    solo = tmp_path / "solo"
    solo.mkdir()
    shutil.copy(paths["nifti"], solo / paths["nifti"].name)  # NO sidecar
    res = ingest_paths([solo], tmp_path / "work")
    assert len(res.volumes) == 1
    (s,) = res.sources
    assert s.synthetic
    assert any(e.startswith("NIfTI descrip contains") for e in s.synthetic_evidence), s.synthetic_evidence
    assert [i.source_id for i in synthetic_issues(res)] == [s.id]


def test_plain_nifti_not_flagged(phantom, tmp_path):
    import nibabel as nib
    vol, _lab, geom = phantom
    p = write_nifti(vol, geom, tmp_path / "a.nii.gz")
    img = nib.load(str(p))
    img.header["descrip"] = b"head scan"  # neutral description, as a real scanner export would carry
    img.header["intent_name"] = b""
    nib.save(img, str(p))
    res = ingest_paths([p], tmp_path / "w")
    (s,) = res.sources
    assert not s.synthetic and s.synthetic_evidence == []
    assert "SYNTHETIC_DATA" not in codes(res)


def _neutralise(dicom_dir):
    for f in dicom_dir.glob("*.dcm"):
        ds = pydicom.dcmread(str(f))
        ds.SeriesDescription = "Axial head 1.5mm"
        ds.Manufacturer, ds.ManufacturerModelName = "Siemens", "Somatom Force"
        for kw in ("StudyDescription", "ImageComments"):
            if kw in ds:
                delattr(ds, kw)
        ds.save_as(str(f))


def test_synthetic_dicom_flagged_by_fields_and_neutral_one_is_not(phantom, tmp_path):
    vol, _lab, geom = phantom
    synth = tmp_path / "synth"
    write_dicom_series(vol, geom, synth, modality="CT")
    res = ingest_paths([synth], tmp_path / "w1")
    (s,) = res.sources
    assert s.synthetic
    ev = " | ".join(s.synthetic_evidence)
    assert "DICOM SeriesDescription contains 'SYNTHETIC'" in ev and "FakeMed" in ev
    assert "SYNTHETIC_DATA" in codes(res, "WARNING")
    assert "SeriesDescription" not in s.metadata and "SYNTHETIC PHANTOM" not in json.dumps(s.metadata)  # PHI-filtered

    neutral = tmp_path / "neutral"
    write_dicom_series(vol, geom, neutral, modality="CT", series_description="Axial head 1.5mm")
    _neutralise(neutral)
    res2 = ingest_paths([neutral], tmp_path / "w2")
    (s2,) = res2.sources
    assert not s2.synthetic and s2.synthetic_evidence == []
    assert "SYNTHETIC_DATA" not in codes(res2)


def test_cbct_model_name_synthetic_marker(phantom, tmp_path):
    vol, _lab, geom = phantom
    write_dicom_series(vol, geom, tmp_path / "c", modality="CBCT", series_description="Axial head")
    res = ingest_paths([tmp_path / "c"], tmp_path / "w")
    (s,) = res.sources
    assert s.synthetic and any("ManufacturerModelName contains 'SYNTHETIC'" in e for e in s.synthetic_evidence)


def test_dicom_seg_flagged(phantom, tmp_path):
    vol, lab, geom = phantom
    files = write_dicom_series(vol, geom, tmp_path / "d", modality="CT")
    seg = write_dicom_seg(lab, geom, files, tmp_path / "d" / "seg.dcm", {1: "soft tissue", 2: "bone"})
    res = ingest_paths([seg], tmp_path / "w")
    (s,) = res.sources
    assert s.format.value == "DICOM_SEG" and s.synthetic
    assert any("FakeMed" in e for e in s.synthetic_evidence), s.synthetic_evidence


def test_sidecar_top_level_flag_marks_every_source_of_the_batch(phantom, tmp_path):
    vol, _lab, geom = phantom
    d = tmp_path / "b"
    d.mkdir()
    # a DICOM-less, neutral NIfTI + a mesh + a sidecar declaring synthetic data
    import nibabel as nib
    p = write_nifti(vol, geom, d / "scan.nii.gz")
    img = nib.load(str(p))
    img.header["descrip"] = b"head scan"
    nib.save(img, str(p))
    v, f = make_icosphere(10.0)
    write_mesh(v, f, d / "m.stl")
    (d / "side.json").write_text(json.dumps({"fdt_sidecar": 1, "synthetic": True, "files": {}}))
    res = ingest_paths([d], tmp_path / "w")
    assert len(res.sources) == 3
    for s in res.sources:
        assert s.synthetic
        assert "sidecar side.json declares synthetic data" in s.synthetic_evidence
    assert len(synthetic_issues(res)) == 3


def test_per_file_sidecar_entry_marks_only_that_file(phantom, tmp_path):
    vol, _lab, geom = phantom
    d = tmp_path / "pf"
    d.mkdir()
    v, f = make_icosphere(10.0)
    write_mesh(v, f, d / "a.stl")
    write_mesh(v, f + 0, d / "b.obj")
    (d / "side.json").write_text(json.dumps({"fdt_sidecar": 1, "files": {"a.stl": {"synthetic": True}}}))
    res = ingest_paths([d], tmp_path / "w")
    by_name = {s.filename: s for s in res.sources}
    assert by_name["a.stl"].synthetic and not by_name["b.obj"].synthetic and not by_name["side.json"].synthetic
    assert [i.source_id for i in synthetic_issues(res)] == [by_name["a.stl"].id]


def test_opaque_json_with_synthetic_flag_is_flagged(tmp_path):
    (tmp_path / "lm.json").write_text(json.dumps({"synthetic": True, "landmarks": {"n": [0, 0, 0]}}))
    res = ingest_paths([tmp_path / "lm.json"], tmp_path / "w")
    (s,) = res.sources
    assert s.synthetic and "declares synthetic data" in s.synthetic_evidence[0]


def test_old_manifest_without_new_fields_loads_with_defaults(phantom, tmp_path):
    from fdt_schema import (Layer, RegistrationSummary, SimulationSummary, SourceRecord, StudyManifest)
    old = {
        "schema_version": "0.1", "engine_version": "0.1.0", "study_id": "s", "created_at": "t",
        "sources": [{"id": "a", "filename": "x.nii.gz", "format": "NIFTI", "sha256": "0" * 64, "size_bytes": 1,
                     "kind": "VOLUME"}],
        "layers": [{"id": "l", "name": "Bone", "structure": "bone", "anatomical_class": "SKELETAL",
                    "data_status": "SEGMENTED", "representation": "SURFACE_MESH", "source_ids": ["a"],
                    "provenance": [{"step": "s", "engine": "e"}]}],
        "qc": {"issues": []},
        "simulations": [{"plan": {"plane_point_mm": [0, 0, 0], "plane_normal": [0, 0, 1],
                                  "translation_mm": [0, 0, 1]}, "status": "failed"}],
        "registrations": [{"parent_study_id": "p", "fixed_source_id": "a", "moving_source_id": "b",
                           "method": "landmarks", "matrix_moving_to_fixed_lps": [[1, 0, 0, 0]] * 4, "iterations": 1}],
    }
    m = StudyManifest.model_validate(old)
    assert m.sources[0].synthetic is False and m.sources[0].synthetic_evidence == []
    assert m.layers[0].synthetic is False
    assert m.simulations[0].synthetic_input is False and m.registrations[0].synthetic_input is False
    assert isinstance(m.sources[0], SourceRecord) and isinstance(m.layers[0], Layer)
    assert isinstance(m.simulations[0], SimulationSummary) and isinstance(m.registrations[0], RegistrationSummary)
