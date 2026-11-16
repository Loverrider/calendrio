import pytest
from pydantic import ValidationError

from fdt_schema import *


def prov():
    return ProvenanceStep(step="s", engine="e", params={"a": 1}, input_sha256=["x"])


def mk(**kw):
    base = dict(name="Bone", structure="bone", anatomical_class="SKELETAL", data_status="SEGMENTED",
                representation="SURFACE_MESH", source_ids=["s1"], provenance=[prov()])
    base.update(kw)
    return Layer(**base)


def test_versions():
    assert ENGINE_VERSION == "0.1.0" and SCHEMA_VERSION == "0.1"


def test_enum_values():
    assert DataStatus.MISSING.value == "MISSING"
    assert {e.value for e in SourceFormat} >= {"DICOM", "DICOM_SEG", "NIFTI", "GLTF", "ARCHIVE"}


def test_layer_ok_and_default_transform():
    l = mk()
    assert l.transform[3] == [0, 0, 0, 1]


def test_transform_must_be_4x4():
    with pytest.raises(ValidationError):
        mk(transform=[[1, 0, 0], [0, 1, 0], [0, 0, 1]])
    with pytest.raises(ValidationError):
        mk(transform=[[1, 0, 0, 0]] * 3)


def test_missing_layer_rules():
    l = Layer(name="m", structure="muscle", anatomical_class="MUSCULAR", data_status="MISSING", representation="NONE")
    assert l.artifact is None
    with pytest.raises(ValidationError):
        Layer(name="m", structure="x", anatomical_class="MUSCULAR", data_status="MISSING", representation="SURFACE_MESH")
    with pytest.raises(ValidationError):
        Layer(name="m", structure="x", anatomical_class="MUSCULAR", data_status="MISSING", representation="NONE",
              artifact="layers/a.glb")


def test_non_missing_needs_source_and_provenance():
    with pytest.raises(ValidationError):
        mk(source_ids=[])
    with pytest.raises(ValidationError):
        mk(provenance=[])


def test_extra_forbidden_and_bad_enum():
    with pytest.raises(ValidationError):
        mk(bogus=1)
    with pytest.raises(ValidationError):
        mk(data_status="GUESSED")


def test_geometry_direction_shape():
    with pytest.raises(ValidationError):
        VolumeGeometry(shape_zyx=[1, 2, 3], spacing_mm=[1, 1, 1], origin_mm=[0, 0, 0], direction=[[1, 0], [0, 1]])


def test_manifest_round_trip():
    src = SourceRecord(filename="a.nii.gz", format="NIFTI", sha256="ab", size_bytes=3, kind="VOLUME", modality="CT",
                       geometry=VolumeGeometry(shape_zyx=[2, 3, 4], spacing_mm=[1, 1, 2], origin_mm=[0, 0, 0],
                                               direction=[[1, 0, 0], [0, 1, 0], [0, 0, 1]], anisotropy_ratio=2.0))
    lay = mk(source_ids=[src.id], geometry_stats=GeometryStats(n_vertices=3, n_faces=1, bbox_min_mm=[0, 0, 0],
             bbox_max_mm=[1, 1, 1], surface_area_mm2=0.5, volume_mm3=None, watertight=False),
             uncertainty=Uncertainty(kind="surface_position", value_mm=0.5, basis="b"),
             biomechanical_properties=BiomechanicalProperties(model="neo_hookean", basis="LITERATURE"))
    sim = SimulationSummary(plan=GenioplastyPlan(plane_point_mm=[0, 0, 0], plane_normal=[0, 0, 1],
                            translation_mm=[0, 0, 5], rotation_deg=[0, 0, 0], roi_radius_mm=40), status="succeeded",
                            solver=SolverSummary(converged=True), quality=QualitySummary(),
                            ensemble=EnsembleSummary(n_samples=0), displacement_stats_mm=DisplacementStats())
    m = StudyManifest(sources=[src], layers=[lay], simulations=[sim],
                      qc=QCReport(issues=[QCIssue(severity="WARNING", code="X", message="m")]))
    js = m.model_dump_json()
    m2 = StudyManifest.model_validate_json(js)
    assert m2 == m
    assert m2.layers[0].data_status is DataStatus.SEGMENTED
    d = m.model_dump(mode="json")
    assert d["layers"][0]["data_status"] == "SEGMENTED" and d["qc"]["issues"][0]["severity"] == "WARNING"
