import dataclasses
from json import dumps as json_dumps

import numpy as np
import pytest

from fdt_ingestion import ingest_paths
from fdt_ingestion.synthetic import (Geometry, rotation_direction, write_dicom_series, write_mha, write_nifti,
                                     write_nrrd)

from ingest_helpers import assert_mapping, codes


def _write(kind, vol, geom, d):
    if kind == "dicom":
        write_dicom_series(vol, geom, d / "dcm")
        return d / "dcm"
    p = {"nifti": "a.nii.gz", "nifti_raw": "a.nii", "nrrd": "a.nrrd", "mha": "a.mha", "mhd": "a.mhd", "mhd_z": "a.mhd"}[kind]
    w = {"nifti": write_nifti, "nifti_raw": write_nifti, "nrrd": write_nrrd, "mha": write_mha, "mhd": write_mha,
         "mhd_z": lambda v, g, p: write_mha(v, g, p, compress=True)}[kind]
    w(vol, geom, d / p)
    return d / p


KINDS = ["dicom", "nifti", "nifti_raw", "nrrd", "mha", "mhd", "mhd_z"]


@pytest.mark.parametrize("kind", KINDS)
def test_roundtrip_identity(kind, phantom, tmp_path):
    vol, lab, geom = phantom
    r = ingest_paths([_write(kind, vol, geom, tmp_path)], tmp_path / "w")
    assert len(r.volumes) == 1, r.issues
    v = next(iter(r.volumes.values()))
    assert_mapping(v, geom, vol.shape)
    assert np.array_equal(v.array.astype(np.int16), vol)
    assert not v.is_label
    assert not [i for i in r.issues if i.severity.value == "ERROR"]


@pytest.mark.parametrize("kind", KINDS)
def test_roundtrip_anisotropic(kind, phantom_aniso, tmp_path):
    vol, lab, geom = phantom_aniso
    assert geom.spacing[2] == 6.0
    r = ingest_paths([_write(kind, vol, geom, tmp_path)], tmp_path / "w")
    v = next(iter(r.volumes.values()))
    assert_mapping(v, geom, vol.shape)
    assert np.array_equal(v.array.astype(np.int16), vol)
    assert "ANISOTROPIC_VOXELS" in codes(r)
    assert r.sources[0].geometry.anisotropy_ratio == pytest.approx(2.0)


@pytest.mark.parametrize("kind", KINDS)
def test_roundtrip_rotated_direction(kind, phantom, tmp_path):
    vol, lab, geom = phantom
    g = dataclasses.replace(geom, direction=rotation_direction(25, 12, -7))
    assert not np.allclose(g.direction, np.eye(3))
    r = ingest_paths([_write(kind, vol, g, tmp_path)], tmp_path / "w")
    v = next(iter(r.volumes.values()))
    assert_mapping(v, g, vol.shape)
    assert np.array_equal(v.array.astype(np.int16), vol)
    assert "NON_ORTHOGONAL_DIRECTION" not in codes(r)


def test_same_world_mapping_across_formats(phantom, tmp_path):
    vol, lab, geom = phantom
    g = dataclasses.replace(geom, direction=rotation_direction(15, 0, 9))
    worlds = []
    for kind in ("dicom", "nifti", "nrrd", "mha"):
        d = tmp_path / kind
        d.mkdir()
        r = ingest_paths([_write(kind, vol, g, d)], d / "w")
        v = next(iter(r.volumes.values()))
        corners = [(0, 0, 0), (47, 55, 47), (10, 20, 30)]
        worlds.append(np.array([v.origin + v.direction @ (np.array([c[2], c[1], c[0]]) * np.array(v.spacing)) for c in corners]))
    for w in worlds[1:]:
        assert np.abs(w - worlds[0]).max() < 1e-3


def test_dicom_two_series_in_folder(phantom, tmp_path):
    vol, lab, geom = phantom
    d = tmp_path / "study"
    write_dicom_series(vol, geom, d / "a", series_description="A")
    mr_geom = dataclasses.replace(geom, spacing=(2.0, 2.0, 4.0), origin=(0.0, 0.0, 0.0))
    write_dicom_series(vol[:20], mr_geom, d / "b", modality="MR")
    # flatten into one folder
    flat = tmp_path / "flat"
    flat.mkdir()
    for sub in ("a", "b"):
        for f in (d / sub).iterdir():
            (flat / f"{sub}_{f.name}").write_bytes(f.read_bytes())
    r = ingest_paths([flat], tmp_path / "w")
    assert len(r.volumes) == 2
    mods = sorted(v.modality for v in r.volumes.values())
    assert mods == ["CT", "MR"]
    shapes = sorted(v.array.shape[0] for v in r.volumes.values())
    assert shapes == [20, 48]


def test_dicom_missing_slice(phantom, tmp_path):
    vol, lab, geom = phantom
    files = write_dicom_series(vol, geom, tmp_path / "dcm")
    files[20].unlink()
    r = ingest_paths([tmp_path / "dcm"], tmp_path / "w")
    assert "MISSING_SLICES" in codes(r)
    v = next(iter(r.volumes.values()))
    assert v.array.shape[0] == 47


def test_dicom_nonuniform_spacing(phantom, tmp_path):
    import pydicom
    vol, lab, geom = phantom
    files = write_dicom_series(vol, geom, tmp_path / "dcm")
    ds = pydicom.dcmread(files[10])
    ipp = [float(x) for x in ds.ImagePositionPatient]
    ipp[2] += 0.6  # shift one slice by 20%
    ds.ImagePositionPatient = ipp
    ds.save_as(files[10])
    r = ingest_paths([tmp_path / "dcm"], tmp_path / "w")
    assert "NONUNIFORM_SLICE_SPACING" in codes(r)


def test_dicom_inconsistent_orientation(phantom, tmp_path):
    import pydicom
    vol, lab, geom = phantom
    files = write_dicom_series(vol, geom, tmp_path / "dcm")
    ds = pydicom.dcmread(files[5])
    ds.ImageOrientationPatient = [0, 1, 0, 1, 0, 0]
    ds.save_as(files[5])
    r = ingest_paths([tmp_path / "dcm"], tmp_path / "w")
    assert "INCONSISTENT_ORIENTATION" in codes(r, "ERROR")
    assert not r.volumes


def test_dicom_metadata_and_phi(phantom, tmp_path):
    from fdt_ingestion.synthetic import FAKE_PHI
    vol, lab, geom = phantom
    write_dicom_series(vol, geom, tmp_path / "dcm")
    r = ingest_paths([tmp_path / "dcm"], tmp_path / "w")
    src = r.sources[0]
    m = src.metadata
    assert m["Modality"] == "CT" and m["KVP"] == 120.0 and m["SliceThickness"] == 3.0
    assert m["PixelSpacing"] == [3.0, 3.0] and m["ConvolutionKernel"] == "H30s"
    assert m["StudyYear"] == "2023" and m["Rows"] == 56 and m["Columns"] == 48 and m["n_slices"] == 48
    blob = src.model_dump_json() + "".join(i.model_dump_json() for i in r.issues)
    blob += "".join(s.model_dump_json() for s in r.sources)
    blob = blob.replace("PHANTOM", "")  # the SYNTHETIC-flag evidence names the keyword; 'PHAN-TOM' is not the operator
    for key, val in FAKE_PHI.items():
        if key == "StudyDate":
            assert val not in blob  # full date must be reduced to the year
            continue
        for token in str(val).split("^"):
            assert token not in blob, (key, token)
    assert "19700102" not in blob and "PHI-ID" not in blob and "Fictional" not in blob
    # UIDs only hashed
    import pydicom
    ds = pydicom.dcmread(next((tmp_path / "dcm").iterdir()))
    assert ds.SeriesInstanceUID not in blob and ds.StudyInstanceUID not in blob


def test_cbct_detection_and_ct_note(phantom, tmp_path):
    vol, lab, geom = phantom
    write_dicom_series(vol, geom, tmp_path / "cb", modality="CBCT")
    write_dicom_series(vol, geom, tmp_path / "ct", modality="CT")
    r1 = ingest_paths([tmp_path / "cb"], tmp_path / "w1")
    r2 = ingest_paths([tmp_path / "ct"], tmp_path / "w2")
    assert r1.sources[0].modality == "CBCT"
    assert r2.sources[0].modality == "CT"
    assert "no clear CBCT" in r2.sources[0].metadata["modality_note"]


def test_nifti_qform_sform_missing(phantom, tmp_path):
    import nibabel as nib
    vol, lab, geom = phantom
    img = nib.Nifti1Image(vol.astype(np.int16).transpose(2, 1, 0), None)  # no affine -> both codes 0
    nib.save(img, tmp_path / "x.nii.gz")
    r = ingest_paths([tmp_path / "x.nii.gz"], tmp_path / "w")
    assert "QFORM_SFORM_MISSING" in codes(r, "WARNING")


def test_nifti_metadata_keeps_affine(phantom, tmp_path):
    vol, lab, geom = phantom
    write_nifti(vol, geom, tmp_path / "a.nii.gz")
    r = ingest_paths([tmp_path / "a.nii.gz"], tmp_path / "w")
    m = r.sources[0].metadata
    assert len(m["original_affine"]) == 4 and m["sform_code"] > 0 or m["qform_code"] > 0
    assert r.sources[0].format.value == "NIFTI"


def test_label_detection(phantom, tmp_path):
    vol, lab, geom = phantom
    write_nifti(lab, geom, tmp_path / "head_seg.nii.gz")
    write_nifti(lab, geom, tmp_path / "plain.nii.gz")
    r = ingest_paths([tmp_path / "head_seg.nii.gz", tmp_path / "plain.nii.gz"], tmp_path / "w")
    by = {s.filename: s for s in r.sources}
    assert by["head_seg.nii.gz"].kind.value == "LABEL_VOLUME"
    assert r.volumes[by["head_seg.nii.gz"].id].is_label
    assert by["plain.nii.gz"].kind.value == "VOLUME"
    assert "LABEL_AMBIGUOUS" in codes(r, "INFO")
    # CT intensities are never a label volume even with a 'seg' name
    write_nifti(vol, geom, tmp_path / "seg_ct.nii.gz")
    r = ingest_paths([tmp_path / "seg_ct.nii.gz"], tmp_path / "w2")
    assert not next(iter(r.volumes.values())).is_label


def test_sidecar_labels_and_modality(phantom, tmp_path):
    import json
    vol, lab, geom = phantom
    write_nifti(lab, geom, tmp_path / "x.nii.gz")
    write_nifti(vol, geom, tmp_path / "ct.nii.gz")
    (tmp_path / "side.json").write_text(json.dumps({
        "fdt_sidecar": 1, "files": {"ct.nii.gz": {"modality": "CBCT"}},
        "labels": {"x.nii.gz": {"1": {"structure": "soft", "anatomical_class": "SOFT_TISSUE"},
                                "3": {"structure": "mandible", "anatomical_class": "SKELETAL"}}},
        "landmarks": {"pogonion": [1, 2, 3]}, "measurements": {"ramus_height_mm": 55}}))
    r = ingest_paths([tmp_path / "x.nii.gz", tmp_path / "ct.nii.gz", tmp_path / "side.json"], tmp_path / "w")
    lv = [v for v in r.volumes.values() if v.is_label][0]
    assert lv.label_names == {1: "soft", 3: "mandible"}
    assert lv.label_info[3]["anatomical_class"] == "SKELETAL"
    assert [v.modality for v in r.volumes.values() if not v.is_label] == ["CBCT"]
    js = [s for s in r.sources if s.format.value == "JSON"][0]
    assert js.kind.value == "METADATA" and js.metadata["landmarks"]["pogonion"] == [1, 2, 3]


def test_opaque_json(tmp_path):
    (tmp_path / "o.json").write_text('{"patient": "x", "a": 1}')
    r = ingest_paths([tmp_path / "o.json"], tmp_path / "w")
    s = r.sources[0]
    assert s.kind.value == "METADATA" and s.metadata["opaque"] is True
    assert s.metadata["top_level_keys"] == ["a", "patient"] and "x" not in json_dumps(s.metadata)


def test_non_orthogonal_direction_qc(tmp_path):
    from fdt_ingestion.context import Ctx
    c = Ctx(tmp_path)
    c.register_volume(filename="x", fmt="NIFTI", sha256="0", size_bytes=1, array=np.zeros((2, 2, 2), np.int16),
                      spacing=(1, 1, 1), origin=(0, 0, 0), direction=[[1, 0.3, 0], [0, 1, 0], [0, 0, 1]],
                      is_label=False, modality=None, metadata={})
    assert "NON_ORTHOGONAL_DIRECTION" in codes(c.result)
