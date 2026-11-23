"""Layers built from synthetic / phantom sources are flagged synthetic and carry the explicit note."""
import pydicom
import pytest

from fdt_ingestion import ingest_paths
from fdt_ingestion.synthetic import write_dicom_series
from fdt_ingestion.synthetic_face import make_face_phantom
from fdt_reconstruction import reconstruct
from fdt_schema import SYNTHETIC_NOTE, DataStatus, StudyManifest

from recon_helpers import codes


@pytest.fixture(scope="module")
def face():
    return make_face_phantom(spacing=(4, 4, 4), supersample=2, seed=1)


def test_face_phantom_ingest_and_reconstruct_all_synthetic(face, tmp_path):
    face.write(tmp_path / "in")
    result = ingest_paths([tmp_path / "in"], tmp_path / "ing")
    layers, rec_issues = reconstruct(result, tmp_path / "out")
    assert all(s.synthetic and s.synthetic_evidence for s in result.sources)
    real = [l for l in layers if l.data_status != DataStatus.MISSING]
    assert real, "the phantom should yield layers"
    for l in real:
        assert l.synthetic, l.name
        assert l.notes[0] == SYNTHETIC_NOTE
    for l in layers:
        if l.data_status == DataStatus.MISSING:  # no data: nothing was derived from the phantom
            assert not l.synthetic
    issues = list(result.issues) + list(rec_issues)
    synth = [i for i in issues if i.code == "SYNTHETIC_DATA"]
    assert {i.source_id for i in synth} == {s.id for s in result.sources}
    assert all(i.severity.value == "WARNING" for i in synth)
    m = StudyManifest(sources=result.sources, layers=layers, qc={"issues": issues})
    again = StudyManifest.model_validate_json(m.model_dump_json())
    assert all(l.synthetic for l in again.layers if l.data_status != DataStatus.MISSING)
    assert all(s.synthetic for s in again.sources)


def test_neutral_dicom_study_is_not_flagged(recon_phantom, tmp_path):
    vol, _lab, geom = recon_phantom
    d = tmp_path / "dcm"
    write_dicom_series(vol, geom, d, modality="CT", series_description="Axial head")
    for f in d.glob("*.dcm"):
        ds = pydicom.dcmread(str(f))
        ds.Manufacturer, ds.ManufacturerModelName = "Siemens", "Somatom Force"
        ds.save_as(str(f))
    result = ingest_paths([d], tmp_path / "ing")
    layers, rec_issues = reconstruct(result, tmp_path / "out")
    assert not any(s.synthetic for s in result.sources)
    assert "SYNTHETIC_DATA" not in codes(list(result.issues) + list(rec_issues))
    real = [l for l in layers if l.data_status != DataStatus.MISSING]
    assert real and not any(l.synthetic or SYNTHETIC_NOTE in l.notes for l in real)
