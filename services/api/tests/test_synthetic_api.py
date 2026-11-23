"""Synthetic / phantom input is flagged end to end: study manifest, simulations, registrations and the export."""
import io
import json
import zipfile

import numpy as np

from conftest import ingest, make_client, run_sim, wait_job
from fdt_api import glb
from fdt_schema import SYNTHETIC_NOTE, SimulationSummary, StudyManifest

API = "/api/v1"
POINTS = np.array([[0, 0, 0], [20, 0, 0], [0, 30, 0], [0, 0, 15]], float)
FACES = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
SHIFT = np.array([7.0, -4.0, 3.0])


def test_synthetic_study_simulation_and_export_are_flagged(tmp_path, phantom_files):
    c = make_client(tmp_path)
    sid, job = ingest(c, [phantom_files["nifti"]])  # phantom NIfTI: self-describing via the header ``descrip``
    assert job["status"] == "succeeded", job
    m = StudyManifest.model_validate(c.get(f"{API}/studies/{sid}").json())
    assert m.sources and all(s.synthetic and s.synthetic_evidence for s in m.sources)
    assert {i.source_id for i in m.qc.issues if i.code == "SYNTHETIC_DATA"} == {s.id for s in m.sources}
    real = [l for l in m.layers if l.data_status.value != "MISSING"]
    assert real and all(l.synthetic and l.notes[0] == SYNTHETIC_NOTE for l in real)

    r = run_sim(c, sid)
    assert r.status_code == 202, r.text
    body = r.json()
    assert wait_job(c, body["job_id"])["status"] == "succeeded"
    s = SimulationSummary.model_validate(c.get(f"{API}/studies/{sid}/simulations/{body['simulation_id']}").json())
    assert s.status == "succeeded" and s.synthetic_input is True and SYNTHETIC_NOTE in s.warnings
    assert any("Not clinically validated" in w for w in s.warnings)
    m2 = StudyManifest.model_validate(c.get(f"{API}/studies/{sid}").json())
    assert all(x.synthetic_input for x in m2.simulations)

    resp = c.get(f"{API}/studies/{sid}/export")
    assert resp.status_code == 200, resp.text
    z = zipfile.ZipFile(io.BytesIO(resp.content))
    man = json.loads(z.read("manifest.json"))
    assert all(x["synthetic"] and x["synthetic_evidence"] for x in man["sources"])
    assert all(l["synthetic"] for l in man["layers"] if l["data_status"] != "MISSING")
    assert all(x["synthetic_input"] for x in man["simulations"])
    assert "SYNTHETIC DATA" in z.read("DEIDENTIFICATION.md").decode()
    assert "phantom_ct" not in json.dumps(man).lower()  # evidence strings carry no file names


def _mesh_study(c, tmp_path, *, sidecar_extra):
    fixed, moving = tmp_path / "fixed.glb", tmp_path / "moving.glb"
    glb.write_glb(fixed, POINTS, FACES)
    glb.write_glb(moving, POINTS + SHIFT, FACES)
    info = {"structure": "skin", "anatomical_class": "SOFT_TISSUE", "frame": "LPS", "unit": "mm",
            "data_status": "MEASURED", "acquisition_method": "SURFACE_SCAN"}
    side = tmp_path / "scan.json"
    side.write_text(json.dumps({"fdt_sidecar": 1, "files": {"fixed.glb": info, "moving.glb": info}, **sidecar_extra}))
    sid, job = ingest(c, [fixed, moving, side])
    assert job["status"] == "succeeded", job
    manifest = c.get(f"{API}/studies/{sid}").json()
    src = {s["filename"]: s["id"] for s in manifest["sources"]}
    body = {"method": "landmarks", "fixed_source_id": src["fixed.glb"], "moving_source_id": src["moving.glb"],
            "fixed_landmarks_mm": POINTS.tolist(), "moving_landmarks_mm": (POINTS + SHIFT).tolist()}
    return sid, manifest, body


def _register(c, sid, body):
    r = c.post(f"{API}/studies/{sid}/registrations", json=body)
    assert r.status_code == 202, r.text
    created = r.json()
    assert wait_job(c, created["job_id"])["status"] == "succeeded"
    return c.get(f"{API}/studies/{created['derived_study_id']}").json()


def test_registration_on_synthetic_sources_is_flagged(tmp_path):
    c = make_client(tmp_path)
    sid, parent, body = _mesh_study(c, tmp_path, sidecar_extra={"synthetic": True})
    assert all(s["synthetic"] for s in parent["sources"])
    child = _register(c, sid, body)
    rec = child["registrations"][-1]
    assert rec["synthetic_input"] is True and SYNTHETIC_NOTE in rec["warnings"]
    moved = [l for l in child["layers"] if l["id"] in rec["moved_layer_ids"]]
    assert moved and all(l["synthetic"] and l["notes"][0] == SYNTHETIC_NOTE for l in moved)
    assert all(l["synthetic"] for l in child["layers"] if l["data_status"] != "MISSING")
    assert any(i["code"] == "SYNTHETIC_DATA" for i in child["qc"]["issues"])


def test_registration_on_non_synthetic_sources_is_not_flagged(tmp_path):
    c = make_client(tmp_path)
    sid, parent, body = _mesh_study(c, tmp_path, sidecar_extra={})
    assert not any(s["synthetic"] for s in parent["sources"])
    child = _register(c, sid, body)
    rec = child["registrations"][-1]
    assert rec["synthetic_input"] is False and SYNTHETIC_NOTE not in rec["warnings"]
    assert not any(l["synthetic"] for l in child["layers"])
    assert not any(i["code"] == "SYNTHETIC_DATA" for i in child["qc"]["issues"])
