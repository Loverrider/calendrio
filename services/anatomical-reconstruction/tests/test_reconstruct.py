import dataclasses
import json

import numpy as np
import pytest
import SimpleITK as sitk
import trimesh

from fdt_ingestion import ingest_paths
from fdt_ingestion.synthetic import (make_head_phantom, make_icosphere, make_tet_cube, rotation_direction,
                                     write_dicom_seg, write_dicom_series, write_mesh, write_nifti, write_tet_mesh)
from fdt_reconstruction import ReconstructionConfig, reconstruct
from fdt_schema import (AnatomicalClass, DataStatus, Layer, Representation, StudyManifest)

from recon_helpers import codes, glb_json, load_glb


def dice(a, b):
    a, b = a.astype(bool), b.astype(bool)
    return 2.0 * (a & b).sum() / (a.sum() + b.sum())


def by_struct(layers, s):
    return [l for l in layers if l.structure == s]


def check_layers_valid(layers):
    for l in layers:
        Layer.model_validate(l.model_dump(mode="json"))
    StudyManifest(layers=layers)  # constructible


def check_glb(layer, out):
    if layer.data_status == DataStatus.MISSING:
        assert layer.artifact is None and layer.geometry_stats is None
        return
    p = out / layer.artifact
    assert p.exists() and layer.artifact == f"layers/{layer.id}.glb"
    m = load_glb(p)
    g = list(m.geometry.values())[0] if isinstance(m, trimesh.Scene) else m
    st = layer.geometry_stats
    assert len(g.vertices) == st.n_vertices and len(g.faces) == st.n_faces
    assert np.allclose(g.bounds[0], st.bbox_min_mm, atol=1e-4) and np.allclose(g.bounds[1], st.bbox_max_mm, atol=1e-4)
    assert g.area == pytest.approx(st.surface_area_mm2, rel=1e-6)
    assert g.is_watertight == st.watertight
    if st.watertight:
        assert st.volume_mm3 > 0 and g.volume == pytest.approx(st.volume_mm3, rel=1e-5)
    j = glb_json(p)
    prim = j["meshes"][0]["primitives"]
    assert len(prim) == 1 and "NORMAL" in prim[0]["attributes"] and "POSITION" in prim[0]["attributes"]
    acc = j["accessors"][prim[0]["attributes"]["POSITION"]]
    assert acc["componentType"] == 5126  # float32
    return g


def run(tmp_path, paths, cfg=None):
    r = ingest_paths(paths, tmp_path / "work")
    out = tmp_path / "out"
    layers, issues = reconstruct(r, out, cfg)
    return r, layers, issues, out


def test_ct_phantom_skin_and_bone(recon_phantom, tmp_path):
    vol, lab, geom = recon_phantom
    g = dataclasses.replace(geom, direction=rotation_direction(18, 7, -11))
    write_dicom_series(vol, g, tmp_path / "ct")
    r, layers, issues, out = run(tmp_path, [tmp_path / "ct"])
    sid = r.sources[0].id
    check_layers_valid(layers)
    skin, bone = by_struct(layers, "skin")[0], by_struct(layers, "bone")
    bone = [b for b in bone if b.data_status != DataStatus.MISSING][0]
    assert skin.anatomical_class == AnatomicalClass.SOFT_TISSUE and skin.data_status == DataStatus.SEGMENTED
    assert bone.name == "Bone (unseparated)" and bone.anatomical_class == AnatomicalClass.SKELETAL
    assert not [l for l in layers if l.structure in ("skull", "mandible")]
    # label volume vs ground truth
    lv = sitk.ReadImage(str(out / "labels" / f"{sid}.nii.gz"))
    assert np.allclose(lv.GetSpacing(), g.spacing, atol=1e-5) and np.allclose(lv.GetOrigin(), g.origin, atol=1e-4)
    assert np.allclose(lv.GetDirection(), g.direction.reshape(-1), atol=1e-5)
    la = sitk.GetArrayFromImage(lv)
    assert la.dtype == np.uint8 and set(np.unique(la)) <= {0, 1, 2}
    assert dice(la == 2, (lab == 2) | (lab == 3)) > 0.95
    assert dice(la == 1, lab == 1) > 0.97
    # provenance
    for l in (skin, bone):
        step = l.provenance[0]
        assert step.engine == "fdt_reconstruction" and step.engine_version == "0.1.0"
        assert step.input_sha256 == [r.sources[0].sha256] and step.timestamp
        assert step.params["label_volume"] == f"labels/{sid}.nii.gz"
        assert step.params["label_map"]["2"] == "bone"
        assert step.params["min_component_mm3"] == 50.0 and "removed_small_components" in step.params
        assert l.provenance[1].step == "marching_cubes"
        assert l.uncertainty.kind == "surface_position"
        assert l.uncertainty.value_mm == pytest.approx(0.5 * np.sqrt(3) * 2.5)
        assert "not validated" in l.uncertainty.basis
        assert l.resolution_mm == [2.5, 2.5, 2.5]
        assert l.acquisition_method.value == "CT"
        assert l.source_ids == [sid]
    assert skin.provenance[0].params["lower_hu"] == -300 and bone.provenance[0].params["lower_hu"] == 300
    assert bone.id in skin.adjacent_layer_ids and skin.id in bone.adjacent_layer_ids
    # transform = index -> LPS
    T = np.array(skin.transform)
    assert np.allclose(T[:3, :3], g.direction @ np.diag(g.spacing)) and np.allclose(T[:3, 3], g.origin)
    # GLBs + world placement through the rotated direction
    gs = check_glb(skin, out)
    check_glb(bone, out)
    nz, ny, nx = vol.shape
    center = g.index_to_world(np.array([(nx - 1) / 2, (ny - 1) / 2, (nz - 1) / 2]))
    assert np.linalg.norm(gs.center_mass - center) < 3.0
    assert gs.volume > 0 and skin.geometry_stats.watertight
    # head ellipsoid volume 4/3 pi 62*76*66 = 1.30e6 mm3 (nasal cavity filled)
    assert skin.geometry_stats.volume_mm3 == pytest.approx(4 / 3 * np.pi * 62 * 76 * 66, rel=0.03)
    # missing inventory
    miss = [l for l in layers if l.data_status == DataStatus.MISSING]
    assert {l.anatomical_class for l in miss} == {AnatomicalClass.MUSCULAR, AnatomicalClass.CARTILAGINOUS}
    for l in miss:
        assert l.representation == Representation.NONE and l.artifact is None and l.geometry_stats is None
        assert l.source_ids == [] and l.provenance == []
    assert any(l.name == "Muscles (no data)" for l in miss)


def test_ct_anisotropic_ok(tmp_path):
    vol, lab, geom = make_head_phantom((48, 56, 48), (3.0, 3.0, 3.0), anisotropic=True, seed=4)
    write_nifti(vol, geom, tmp_path / "ct.nii.gz")
    (tmp_path / "s.json").write_text(json.dumps({"fdt_sidecar": 1, "files": {"ct.nii.gz": {"modality": "CT"}}}))
    r, layers, issues, out = run(tmp_path, [tmp_path / "ct.nii.gz", tmp_path / "s.json"])
    assert "MODALITY_ASSUMED_CT" not in codes(issues)
    sid = [s.id for s in r.sources if s.kind.value == "VOLUME"][0]
    la = sitk.GetArrayFromImage(sitk.ReadImage(str(out / "labels" / f"{sid}.nii.gz")))
    assert dice(la == 2, (lab == 2) | (lab == 3)) > 0.95 and dice(la == 1, lab == 1) > 0.97
    skin = by_struct(layers, "skin")[0]
    assert skin.resolution_mm == [3.0, 3.0, 6.0]
    assert skin.uncertainty.value_mm == pytest.approx(0.5 * np.sqrt(9 + 9 + 36))
    check_glb(skin, out)


def test_small_components_removed_and_recorded(recon_phantom, tmp_path):
    vol, lab, geom = recon_phantom
    v2 = vol.copy()
    v2[2:4, 2:4, 2:4] = 1500  # isolated 8-voxel bright speck in the air (125 mm3 per... 8*15.6=125) -> outside body
    v2[30:32, 30:32, 30:32] = 1500  # inside soft tissue/brain region: connected to body, small bone speck (2 voxels wide)
    write_nifti(v2, geom, tmp_path / "ct.nii.gz")
    cfg = ReconstructionConfig(min_component_mm3=200.0)
    r, layers, issues, out = run(tmp_path, [tmp_path / "ct.nii.gz"], cfg)
    bone = [l for l in layers if l.structure == "bone" and l.data_status != DataStatus.MISSING][0]
    rem = bone.provenance[0].params["removed_small_components"]
    assert rem["bone"] >= 1 and rem["bone_voxels"] >= 8
    assert bone.provenance[0].params["min_component_mm3"] == 200.0
    sid = r.sources[0].id
    la = sitk.GetArrayFromImage(sitk.ReadImage(str(out / "labels" / f"{sid}.nii.gz")))
    assert la[2:4, 2:4, 2:4].max() == 0  # speck outside the body is not in the labels
    assert (la[30:32, 30:32, 30:32] == 1).all()  # small bone speck demoted to soft tissue


def test_cbct_uncalibrated_warning(tmp_path):
    vol, lab, geom = make_head_phantom((48, 56, 48), (3.0, 3.0, 3.0), seed=7)
    # uncalibrated grey values: arbitrary affine mapping of the HU-like phantom
    grey = np.clip((vol.astype(np.float32) + 1000) * 3.0, 0, 65000).astype(np.uint16)
    from fdt_ingestion.synthetic import write_dicom_series as w
    # write via DICOM CBCT (stored values = grey, intercept handled by writer): shift back so reading gives grey
    vol_in = (grey.astype(np.int32) - 0).astype(np.int32)
    vol_in = np.clip(vol_in, -1024, 30000).astype(np.int16)
    w(vol_in, geom, tmp_path / "cb", modality="CBCT")
    r, layers, issues, out = run(tmp_path, [tmp_path / "cb"])
    assert r.sources[0].modality == "CBCT"
    assert "CBCT_UNCALIBRATED_THRESHOLD" in codes(issues, "WARNING")
    bone = [l for l in layers if l.structure == "bone" and l.data_status != DataStatus.MISSING]
    assert bone and bone[0].acquisition_method.value == "CBCT"
    assert bone[0].provenance[0].params["method"] == "multi_otsu"
    la = sitk.GetArrayFromImage(sitk.ReadImage(str(out / "labels" / f"{r.sources[0].id}.nii.gz")))
    assert dice(la == 2, (lab == 2) | (lab == 3)) > 0.9
    check_layers_valid(layers)


def test_mr_has_skin_only(tmp_path):
    vol, lab, geom = make_head_phantom((48, 56, 48), (3.0, 3.0, 3.0), seed=8)
    rng = np.random.default_rng(0)
    mr = np.where(lab > 0, 400.0, 0.0)
    mr[(lab == 2) | (lab == 3)] = 60.0  # bone dark on MR
    mr = (mr + rng.normal(0, 15, mr.shape)).clip(0, 4000).astype(np.int16)
    write_dicom_series(mr, geom, tmp_path / "mr", modality="MR")
    r, layers, issues, out = run(tmp_path, [tmp_path / "mr"])
    assert r.sources[0].modality == "MR"
    assert "MR_BONE_NOT_SEGMENTED" in codes(issues, "WARNING")
    real = [l for l in layers if l.data_status != DataStatus.MISSING]
    assert [l.structure for l in real] == ["skin"]
    assert real[0].acquisition_method.value == "MR" and real[0].provenance[0].params["method"] == "otsu"
    skin_missing_bone = [l for l in layers if l.anatomical_class == AnatomicalClass.SKELETAL]
    assert len(skin_missing_bone) == 1 and skin_missing_bone[0].data_status == DataStatus.MISSING
    check_glb(real[0], out)
    check_layers_valid(layers)


def test_label_volume_named_layers_with_sidecar(recon_phantom, tmp_path):
    vol, lab, geom = recon_phantom
    write_nifti(lab, geom, tmp_path / "seg.nii.gz")
    (tmp_path / "s.json").write_text(json.dumps({"fdt_sidecar": 1, "labels": {"seg.nii.gz": {
        "1": {"structure": "soft tissue"}, "2": {"structure": "skull"},
        "3": {"structure": "mandible", "anatomical_class": "SKELETAL"}}}}))
    r, layers, issues, out = run(tmp_path, [tmp_path / "seg.nii.gz", tmp_path / "s.json"])
    real = {l.structure: l for l in layers if l.data_status != DataStatus.MISSING}
    assert set(real) == {"soft_tissue", "skull", "mandible"}
    assert real["skull"].anatomical_class == AnatomicalClass.SKELETAL  # keyword table
    assert real["soft_tissue"].anatomical_class == AnatomicalClass.SOFT_TISSUE
    assert real["mandible"].provenance[0].params["class_basis"] == "sidecar"
    assert real["skull"].provenance[0].params["class_basis"] == "keyword table"
    for l in real.values():
        assert l.acquisition_method.value == "SEGMENTATION_FILE" and l.data_status == DataStatus.SEGMENTED
        check_glb(l, out)
    assert real["mandible"].geometry_stats.volume_mm3 == pytest.approx(float((lab == 3).sum()) * 2.5**3, rel=0.08)
    assert real["soft_tissue"].id in real["skull"].adjacent_layer_ids
    assert {l.anatomical_class for l in layers if l.data_status == DataStatus.MISSING} == {
        AnatomicalClass.MUSCULAR, AnatomicalClass.CARTILAGINOUS}
    sid = [s.id for s in r.sources if s.kind.value == "LABEL_VOLUME"][0]
    lab_saved = sitk.GetArrayFromImage(sitk.ReadImage(str(out / "labels" / f"{sid}.nii.gz")))
    assert np.array_equal(lab_saved, lab)


def test_label_volume_without_names(recon_phantom, tmp_path):
    vol, lab, geom = recon_phantom
    write_nifti(lab, geom, tmp_path / "x_label.nii.gz")
    r, layers, issues, out = run(tmp_path, [tmp_path / "x_label.nii.gz"])
    names = sorted(l.name for l in layers if l.data_status != DataStatus.MISSING)
    assert names == ["Label 1", "Label 2", "Label 3"]
    assert all(l.anatomical_class == AnatomicalClass.OTHER for l in layers if l.data_status != DataStatus.MISSING)


def test_dicom_seg_to_layers(tmp_path):
    vol, lab, geom = make_head_phantom((40, 48, 40), (3.0, 3.0, 3.0), seed=9)
    files = write_dicom_series(vol, geom, tmp_path / "ct")
    write_dicom_seg(lab, geom, files, tmp_path / "seg" / "seg.dcm", {2: "Skull", 3: "Mandible", 1: "Masseter muscle"})
    r = ingest_paths([tmp_path / "seg" / "seg.dcm"], tmp_path / "w")
    layers, issues = reconstruct(r, tmp_path / "out")
    real = {l.name: l for l in layers if l.data_status != DataStatus.MISSING}
    assert set(real) == {"Masseter muscle", "Skull", "Mandible"}
    assert real["Masseter muscle"].anatomical_class == AnatomicalClass.MUSCULAR
    assert real["Mandible"].anatomical_class == AnatomicalClass.SKELETAL
    # mandible mesh volume matches ground truth mandible volume
    assert real["Mandible"].geometry_stats.volume_mm3 == pytest.approx(float((lab == 3).sum()) * 27.0, rel=0.1)
    # and its bbox lies where the mandible voxels are (world placement)
    idx = np.argwhere(lab == 3)
    w = geom.index_to_world(idx[:, ::-1])
    bb = real["Mandible"].geometry_stats
    assert np.all(np.array(bb.bbox_min_mm) <= w.min(0) + 1e-3) and np.all(np.array(bb.bbox_max_mm) >= w.max(0) - 1e-3)
    assert np.all(np.array(bb.bbox_min_mm) >= w.min(0) - 3.0)


def test_mesh_passthrough_ras_and_status(tmp_path):
    v, f = make_icosphere(50.0, 2, center=(10.0, 20.0, 30.0))
    write_mesh(v, f, tmp_path / "skin.stl")
    (tmp_path / "s.json").write_text(json.dumps({"fdt_sidecar": 1, "files": {"skin.stl": {
        "structure": "skin", "anatomical_class": "SOFT_TISSUE", "frame": "RAS", "unit": "mm",
        "acquisition_method": "SURFACE_SCAN"}}}))
    r, layers, issues, out = run(tmp_path, [tmp_path / "skin.stl", tmp_path / "s.json"])
    l = [x for x in layers if x.data_status != DataStatus.MISSING][0]
    assert l.data_status == DataStatus.MEASURED and l.acquisition_method.value == "SURFACE_SCAN"
    assert np.allclose(l.transform, np.diag([-1.0, -1.0, 1.0, 1.0]))
    g = check_glb(l, out)
    c = np.array(l.geometry_stats.bbox_min_mm) + (np.array(l.geometry_stats.bbox_max_mm) - np.array(l.geometry_stats.bbox_min_mm)) / 2
    assert np.allclose(c, [-10.0, -20.0, 30.0], atol=1e-3)  # RAS -> LPS flips x and y
    assert l.geometry_stats.volume_mm3 > 0 and l.provenance[0].step == "mesh_passthrough"
    assert l.provenance[0].params["axis_flip"].startswith("x,y negated")
    assert l.resolution_mm is None and l.uncertainty is None
    assert l.source_ids == [[s.id for s in r.sources if s.format.value == "STL"][0]]
    check_layers_valid(layers)


def test_mesh_passthrough_metres_declared(tmp_path):
    v, f = make_icosphere(0.09, 2, center=(0.01, 0.0, 0.0))
    write_mesh(v, f, tmp_path / "m.ply")
    (tmp_path / "s.json").write_text(json.dumps({"fdt_sidecar": 1, "files": {"m.ply": {
        "structure": "mandible", "frame": "LPS", "unit": "m"}}}))
    r, layers, issues, out = run(tmp_path, [tmp_path / "m.ply", tmp_path / "s.json"])
    l = [x for x in layers if x.data_status != DataStatus.MISSING][0]
    st = l.geometry_stats
    assert st.bbox_max_mm[0] == pytest.approx(100.0, abs=0.01) and st.bbox_min_mm[0] == pytest.approx(-80.0, abs=0.01)
    assert np.allclose(np.array(l.transform)[:3, :3], np.eye(3) * 1000.0)
    assert l.anatomical_class == AnatomicalClass.SKELETAL  # keyword table
    assert l.data_status == DataStatus.SEGMENTED and "status not declared; assumed derived segmentation" in l.notes
    assert l.provenance[0].params["unit_declared"] == "m"
    check_glb(l, out)


def test_mesh_without_declarations(tmp_path):
    v, f = make_icosphere(60.0, 1)
    write_mesh(v, f, tmp_path / "thing.obj")
    r, layers, issues, out = run(tmp_path, [tmp_path / "thing.obj"])
    l = [x for x in layers if x.data_status != DataStatus.MISSING][0]
    assert l.data_status == DataStatus.SEGMENTED
    assert any("frame not declared" in n for n in l.notes) and any("unit not declared" in n for n in l.notes)
    assert l.anatomical_class == AnatomicalClass.OTHER


def test_inward_winding_is_flipped(tmp_path):
    v, f = make_icosphere(60.0, 1)
    write_mesh(v, f[:, ::-1], tmp_path / "inward.stl")
    r, layers, issues, out = run(tmp_path, [tmp_path / "inward.stl"])
    l = [x for x in layers if x.data_status != DataStatus.MISSING][0]
    assert l.geometry_stats.volume_mm3 > 0
    assert any("flipped" in n for n in l.notes)


def test_tet_mesh_layer(tmp_path):
    nodes, tets = make_tet_cube(40.0, 3)
    write_tet_mesh(nodes, tets, tmp_path / "t.vtu")
    r, layers, issues, out = run(tmp_path, [tmp_path / "t.vtu"])
    l = [x for x in layers if x.data_status != DataStatus.MISSING][0]
    assert l.representation == Representation.TET_MESH
    assert l.geometry_stats.volume_mm3 == pytest.approx(40.0**3, rel=1e-6)
    assert l.provenance[0].params["n_tets"] == len(tets)
    check_glb(l, out)


def test_decimation_never_silent(recon_phantom, tmp_path):
    vol, lab, geom = recon_phantom
    write_nifti(vol, geom, tmp_path / "ct.nii.gz")
    cfg = ReconstructionConfig(max_faces=1000, decimation_target_faces=500)
    r, layers, issues, out = run(tmp_path, [tmp_path / "ct.nii.gz"], cfg)
    skin = by_struct(layers, "skin")[0]
    txt = " ".join(skin.notes)
    assert "faces" in txt and ("decimated" in txt or "NOT applied" in txt)
    if "NOT applied" in txt:
        assert "DECIMATION_SKIPPED" in codes(issues, "WARNING")
        assert skin.geometry_stats.n_faces > 1000
    else:
        assert any(p.step == "decimation" for p in skin.provenance)


def test_unknown_modality_no_layers(tmp_path):
    vol = np.full((20, 20, 20), 100, np.int16)
    write_nifti(vol, make_head_phantom((8, 8, 8), (1, 1, 1))[2], tmp_path / "flat.nii.gz")
    r, layers, issues, out = run(tmp_path, [tmp_path / "flat.nii.gz"])
    assert "MODALITY_UNKNOWN" in codes(issues)
    assert all(l.data_status == DataStatus.MISSING for l in layers) and len(layers) == 4


def test_empty_result_gives_all_missing(tmp_path):
    from fdt_ingestion import IngestionResult
    layers, issues = reconstruct(IngestionResult(), tmp_path / "o")
    assert len(layers) == 4 and all(l.data_status == DataStatus.MISSING for l in layers)
    check_layers_valid(layers)
