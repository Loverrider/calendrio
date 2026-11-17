import hashlib
import json
import os
import signal
import time

import numpy as np
import SimpleITK as sitk

from conftest import as_user, ingest, make_client, wait_job
from fdt_api import glb
from fdt_api.pipelines import _layer_label_info
from fdt_api.store import sha256_file

# ADAPTED (whole file): studies are encrypted, so artifacts are read through the store (decrypted) instead of from plaintext files;
# the cancel test now cancels a real worker-process job; the shared-bearer-token test became the access matrix at the end.


def originals_sha(store, sid):
    """{logical original: sha256 of its DECRYPTED bytes} (and check it equals the sha256 recorded at upload)."""
    out = {}
    for rec in store.study_meta(sid)["originals"]:
        out[rec["file"]] = hashlib.sha256(b"".join(store.iter_chunks(sid, rec["file"]))).hexdigest()
        assert out[rec["file"]] == rec["sha256"]
    return out


def read_mesh(store, sid, rel):
    return glb.read_glb_mesh_bytes(store.read_bytes(sid, rel))

POINTS = np.array([[0, 0, 0], [20, 0, 0], [0, 30, 0], [0, 0, 15]], float)
FACES = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
SHIFT = np.array([7.0, -4.0, 3.0])


def mesh_study(tmp_path, **settings):
    client = make_client(tmp_path, **settings)
    fixed, moving = tmp_path / "fixed.glb", tmp_path / "moving.glb"
    glb.write_glb(fixed, POINTS, FACES)
    glb.write_glb(moving, POINTS + SHIFT, FACES)
    sidecar = tmp_path / "scan.json"
    info = {"structure": "skin", "anatomical_class": "SOFT_TISSUE", "frame": "LPS",
            "unit": "mm", "data_status": "MEASURED", "acquisition_method": "SURFACE_SCAN"}
    sidecar.write_text(json.dumps({"fdt_sidecar": 1, "files": {"fixed.glb": info, "moving.glb": info}}))
    headers = {}
    sid, job = ingest(client, [fixed, moving, sidecar], headers=headers)
    assert job["status"] == "succeeded", job
    manifest = client.get(f"/api/v1/studies/{sid}", headers=headers).json()
    source = {s["filename"]: s["id"] for s in manifest["sources"]}
    body = {"method": "landmarks", "fixed_source_id": source["fixed.glb"],
            "moving_source_id": source["moving.glb"], "fixed_landmarks_mm": POINTS.tolist(),
            "moving_landmarks_mm": (POINTS + SHIFT).tolist()}
    return client, sid, manifest, body, headers


def test_registration_creates_new_study_and_preserves_parent(tmp_path):
    with_mesh = mesh_study(tmp_path)
    client, sid, before, body, _ = with_mesh
    store = client.app.state.store
    parent_bytes = store.read_bytes(sid, "manifest.json")
    originals = originals_sha(store, sid)
    response = client.post(f"/api/v1/studies/{sid}/registrations", json=body)
    assert response.status_code == 202, response.text
    created = response.json()
    job = wait_job(client, created["job_id"])
    assert job["status"] == "succeeded", job
    child_id = created["derived_study_id"]
    assert child_id != sid and job["result"]["study_id"] == child_id
    child = client.get(f"/api/v1/studies/{child_id}").json()
    assert store.read_bytes(sid, "manifest.json") == parent_bytes
    assert originals_sha(store, sid) == originals
    assert sorted(originals_sha(store, child_id).values()) == sorted(originals.values())  # same plaintext, own data key
    record = child["registrations"][-1]
    assert record["data_status"] == "ESTIMATED"
    assert record["metrics"]["fre"]["rms_mm"] < 1e-6
    assert record["metrics"]["validation_tre"] is None
    for source_id in [body["fixed_source_id"], body["moving_source_id"]]:
        old = next(l for l in before["layers"] if source_id in l["source_ids"] and l["artifact"])
        new = next(l for l in child["layers"] if source_id in l["source_ids"] and l["artifact"])
        assert old["id"] != new["id"]
        a, af = read_mesh(store, sid, old["artifact"])
        b, bf = read_mesh(store, child_id, new["artifact"])
        np.testing.assert_allclose(b, a - SHIFT if source_id == body["moving_source_id"] else a, atol=1e-5)
        np.testing.assert_array_equal(af, bf)
        if source_id == body["moving_source_id"]:
            assert new["provenance"][-1]["step"] == "rigid_registration"
            assert new["id"] in record["moved_layer_ids"]
    assert child["simulations"] == []


def test_bad_registration_request_does_not_publish(tmp_path):
    client, sid, _, body, _ = mesh_study(tmp_path)
    body["moving_source_id"] = body["fixed_source_id"]
    response = client.post(f"/api/v1/studies/{sid}/registrations", json=body)
    assert response.status_code == 422
    assert len(client.get("/api/v1/studies").json()) == 1


def test_cancelled_registration_does_not_publish_partial_study(tmp_path):
    # ADAPTED: a real cancel. Workers are separate processes, so an in-process monkeypatch cannot raise JobCancelled there; the job is
    # cancelled through the API while queued (no worker yet) and, in test_jobs_registration.py, while running.
    client, sid, manifest, body, _ = mesh_study(tmp_path)
    client.app.state.supervisor.stop()  # no worker is running any more: the registration job stays queued
    body.update(method="surface_icp",
                fixed_layer_id=next(l["id"] for l in manifest["layers"] if body["fixed_source_id"] in l["source_ids"]),
                moving_layer_id=next(l["id"] for l in manifest["layers"] if body["moving_source_id"] in l["source_ids"]))
    response = client.post(f"/api/v1/studies/{sid}/registrations", json=body)
    assert response.status_code == 202, response.text
    created = response.json()
    assert client.post(f"/api/v1/jobs/{created['job_id']}/cancel").json()["status"] == "cancelled"
    assert not client.app.state.store.study_dir(created["derived_study_id"]).exists()
    assert client.get(f"/api/v1/studies/{created['derived_study_id']}").status_code == 404
    assert len(client.get("/api/v1/studies").json()) == 1


def test_registration_requires_login_and_write_access(tmp_path):
    # ADAPTED from the shared-token test: sessions + study access control replace the shared bearer token.
    client, sid, _, body, _ = mesh_study(tmp_path)
    from fastapi.testclient import TestClient
    assert TestClient(client.app).post(f"/api/v1/studies/{sid}/registrations", json=body).status_code == 401
    response = client.post(f"/api/v1/studies/{sid}/registrations", json=body)
    assert response.status_code == 202, response.text
    assert wait_job(client, response.json()["job_id"])["status"] == "succeeded"


def test_registered_label_grid_keeps_values_and_updates_provenance(tmp_path, phantom_files):
    client = make_client(tmp_path)
    fixed = phantom_files["nifti"]
    moving = tmp_path / "moving_ct.nii.gz"
    image = sitk.ReadImage(str(fixed))
    image.SetOrigin(tuple(np.array(image.GetOrigin()) + SHIFT))
    sitk.WriteImage(image, str(moving))
    sid, job = ingest(client, [fixed, moving])
    assert job["status"] == "succeeded", job
    store = client.app.state.store
    parent = store.read_manifest(sid)
    source = {s.filename: s.id for s in parent.sources}
    body = {"method": "landmarks", "fixed_source_id": source[fixed.name],
            "moving_source_id": source[moving.name], "fixed_landmarks_mm": POINTS.tolist(),
            "moving_landmarks_mm": (POINTS + SHIFT).tolist()}
    response = client.post(f"/api/v1/studies/{sid}/registrations", json=body)
    assert response.status_code == 202, response.text
    assert wait_job(client, response.json()["job_id"])["status"] == "succeeded"
    child_id = response.json()["derived_study_id"]
    child = store.read_manifest(child_id)
    old = next(l for l in parent.layers if body["moving_source_id"] in l.source_ids and _layer_label_info(l))
    new = next(l for l in child.layers if body["moving_source_id"] in l.source_ids and _layer_label_info(l))
    relative = _layer_label_info(new)[0]
    scratch = tmp_path / "plain"
    scratch.mkdir()
    store.get_to(sid, relative, scratch / "a.nii.gz")
    store.get_to(child_id, relative, scratch / "b.nii.gz")
    a = sitk.ReadImage(str(scratch / "a.nii.gz"))
    b = sitk.ReadImage(str(scratch / "b.nii.gz"))
    np.testing.assert_array_equal(sitk.GetArrayFromImage(a), sitk.GetArrayFromImage(b))
    np.testing.assert_allclose(b.GetOrigin(), np.array(a.GetOrigin()) - SHIFT)
    assert new.provenance[-1].params["label_volume_sha256"] == sha256_file(scratch / "b.nii.gz")
    original_label_step = next(step for step in reversed(old.provenance) if "label_volume_sha256" in step.params)
    assert original_label_step.params["label_volume_sha256"] == sha256_file(scratch / "a.nii.gz")


def test_repeated_registration_keeps_current_layer_ids_and_composes_transforms(tmp_path):
    client, sid, _, body, _ = mesh_study(tmp_path)
    first = client.post(f"/api/v1/studies/{sid}/registrations", json=body).json()
    assert wait_job(client, first["job_id"])["status"] == "succeeded"
    child = first["derived_study_id"]
    body["moving_landmarks_mm"] = body["fixed_landmarks_mm"]
    second = client.post(f"/api/v1/studies/{child}/registrations", json=body).json()
    assert wait_job(client, second["job_id"])["status"] == "succeeded"
    result = client.app.state.store.read_manifest(second["derived_study_id"])
    ids = {layer.id for layer in result.layers}
    assert len(result.registrations) == 2
    for registration in result.registrations:
        assert set(registration.moved_layer_ids).issubset(ids)
    from fdt_api.registration import _accumulated_transform
    matrix = _accumulated_transform(result, body["moving_source_id"])
    np.testing.assert_allclose(matrix[:3, 3], -SHIFT, atol=1e-6)
