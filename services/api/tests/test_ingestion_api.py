import hashlib
import json
import os
import stat
import zipfile
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from conftest import CHIN_CENTER, ingest, layer, make_client, upload, wait_job
from fdt_api import glb
from fdt_schema import StudyManifest

API = "/api/v1"


def test_health(shared):
    r = shared["client"].get(f"{API}/health")
    # ADAPTED: /health additionally reports the auth / encryption modes ("auth":"disabled" drives the UI demo banner)
    assert r.status_code == 200 and r.json() == {"status": "ok", "engine_version": "0.1.0", "auth": "required", "encryption": "required"}
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"


def _check_manifest(m: dict):
    mf = StudyManifest.model_validate(m)
    structs = {(l.structure, l.data_status.value) for l in mf.layers}
    assert ("skin", "SEGMENTED") in structs and ("bone", "SEGMENTED") in structs
    missing = [l for l in mf.layers if l.data_status.value == "MISSING"]
    assert len(missing) >= 2 and all(l.artifact is None and l.geometry_stats is None for l in missing)
    assert mf.simulations == []
    codes = {i.code for i in mf.qc.issues}
    assert "LAYER_CLASS_MISSING" in codes  # reconstruction issues are in the manifest QC
    assert any(s.format.value in ("NIFTI", "DICOM") for s in mf.sources)
    return mf


def test_nifti_upload_manifest(shared):
    mf = _check_manifest(shared["manifest"])
    assert mf.study_id == shared["study_id"]
    assert "MODALITY_ASSUMED_CT" in {i.code for i in mf.qc.issues}  # ingestion + reconstruction issues merged


def test_dicom_zip_upload_manifest(tmp_path, phantom_files):
    c = make_client(tmp_path)
    sid, job = ingest(c, [phantom_files["zip"]])
    assert job["status"] == "succeeded", job
    assert job["result"]["study_id"] == sid
    mf = _check_manifest(c.get(f"{API}/studies/{sid}").json())
    assert any(s.format.value == "DICOM" for s in mf.sources)
    assert any(s.format.value == "ARCHIVE" for s in mf.sources)


def test_folder_upload_keeps_relative_paths(tmp_path, phantom_files):
    files = sorted(Path(phantom_files["dicom_dir"]).glob("*"))
    c = make_client(tmp_path)
    names = [f"scan/series1/../series1/{f.name}" for f in files]
    sid, job = ingest(c, files, names=names)
    assert job["status"] == "succeeded", job
    mf = c.get(f"{API}/studies/{sid}").json()
    assert any(s["format"] == "DICOM" for s in mf["sources"])
    meta = c.app.state.store.study_meta(sid)  # ADAPTED: study.json is encrypted on disk; read through the store
    assert all(v.startswith("scan/series1/") and ".." not in v for v in meta["files"].values())


def test_study_list_and_job_shape(shared):
    c = shared["client"]
    lst = c.get(f"{API}/studies").json()
    row = next(r for r in lst if r["study_id"] == shared["study_id"])
    assert row["status"] == "ready" and row["n_layers"] == len(shared["manifest"]["layers"]) and row["n_sources"] >= 1
    meta = c.app.state.store.study_meta(shared["study_id"])  # ADAPTED: study.json is encrypted at rest
    j = c.get(f"{API}/jobs/{meta['ingestion_job_id']}").json()
    assert set(j) == {"job_id", "kind", "status", "progress", "stage", "error", "result"}
    assert j["kind"] == "ingestion" and j["status"] == "succeeded" and j["progress"] == 1.0


def test_manifest_404_until_finished(tmp_path, phantom_files):
    c = make_client(tmp_path)
    r = upload(c, [phantom_files["nifti"]])
    sid = r.json()["study_id"]
    r0 = c.get(f"{API}/studies/{sid}")
    assert r0.status_code in (200, 404)  # 404 until the job finished; never a 5xx
    wait_job(c, r.json()["job_id"])
    assert c.get(f"{API}/studies/{sid}").status_code == 200


def test_layer_glb_matches_geometry_stats(shared):
    c, sid, m = shared["client"], shared["study_id"], shared["manifest"]
    for structure in ("skin", "bone"):
        l = layer(m, structure)
        r = c.get(f"{API}/studies/{sid}/layers/{l['id']}/mesh")
        assert r.status_code == 200 and r.headers["content-type"] == "model/gltf-binary"
        doc, binb = glb.parse_glb(r.content)
        prim = doc["meshes"][0]["primitives"]
        assert len(prim) == 1
        pos = glb.read_accessor(doc, binb, prim[0]["attributes"]["POSITION"])
        gs = l["geometry_stats"]
        assert len(pos) == gs["n_vertices"]
        np.testing.assert_allclose(pos.min(0), gs["bbox_min_mm"], atol=1e-3)
        np.testing.assert_allclose(pos.max(0), gs["bbox_max_mm"], atol=1e-3)
        # canonical LPS: bbox inside the volume extent, skin larger than bone
    sk, bo = layer(m, "skin")["geometry_stats"], layer(m, "bone")["geometry_stats"]
    assert np.all(np.array(sk["bbox_min_mm"]) <= np.array(bo["bbox_min_mm"]) + 1e-3)


def test_missing_layer_mesh_is_404(shared):
    c, sid, m = shared["client"], shared["study_id"], shared["manifest"]
    miss = next(l for l in m["layers"] if l["data_status"] == "MISSING")
    r = c.get(f"{API}/studies/{sid}/layers/{miss['id']}/mesh")
    assert r.status_code == 404 and "detail" in r.json()
    assert c.get(f"{API}/studies/{sid}/layers/{'0' * 8}-0000-4000-8000-{'0' * 12}/mesh").status_code == 404


def test_originals_read_only_and_identical(shared):
    # ADAPTED for encryption at rest: files on disk are ciphertext (chmod 0400, immutable); the sha256 recorded at upload and the
    # original bytes are checked on the DECRYPTED stream.
    sid = shared["study_id"]
    store = shared["client"].app.state.store
    odir = shared["data"] / "studies" / sid / "originals"
    files = [p for p in odir.iterdir()]
    assert files
    meta = store.study_meta(sid)
    recorded = {r["file"]: r for r in meta["originals"]}
    for p in files:
        mode = p.stat()
        if os.name == "nt":
            assert mode.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY
        else:
            assert stat.S_IMODE(mode.st_mode) == 0o400
        assert p.name.endswith(".enc")
        logical = "originals/" + p.name[: -len(".enc")]
        plain = b"".join(store.iter_chunks(sid, logical))
        assert recorded[logical]["sha256"] == hashlib.sha256(plain).hexdigest()
        assert p.read_bytes()[:4] == b"FDTE" and plain[:64] not in p.read_bytes()  # ciphertext, not plaintext
        if recorded[logical]["relpath"].endswith("phantom_ct.nii.gz"):
            assert plain == Path(shared["nifti"]).read_bytes()
    mf = shared["manifest"]
    assert {s["sha256"] for s in mf["sources"]} <= {r["sha256"] for r in recorded.values()}


def test_corrupt_upload_yields_error_qc(tmp_path):
    bad = tmp_path / "broken.nii.gz"
    bad.write_bytes(b"\x1f\x8b\x08\x00this is not a gzip stream at all" * 10)
    junk = tmp_path / "notes.txt"
    junk.write_text("hello")
    c = make_client(tmp_path)
    sid, job = ingest(c, [bad, junk])
    assert job["status"] == "succeeded"  # no crash: the study exists and explains itself
    mf = StudyManifest.model_validate(c.get(f"{API}/studies/{sid}").json())
    errs = [i for i in mf.qc.issues if i.severity.value == "ERROR"]
    assert errs and any(i.code == "NO_USABLE_SOURCES" for i in errs)
    assert all(l.data_status.value == "MISSING" for l in mf.layers)
    assert next(i for i in errs if i.code == "NO_USABLE_SOURCES").message.startswith("No usable volume or mesh")


def test_empty_zero_byte_file(tmp_path):
    z = tmp_path / "empty.dcm"
    z.write_bytes(b"")
    c = make_client(tmp_path)
    sid, job = ingest(c, [z])
    assert job["status"] == "succeeded"
    assert any(i["severity"] == "ERROR" for i in c.get(f"{API}/studies/{sid}").json()["qc"]["issues"])


def test_non_uuid_ids_rejected(shared):
    c = shared["client"]
    for path in ["/studies/not-a-uuid", "/studies/..%2f..%2fetc", "/jobs/xyz", "/jobs/..", "/studies/x/layers/y/mesh",
                 "/studies/x/simulations/y", f"/studies/{shared['study_id']}/layers/..%2fmanifest/mesh",
                 f"/studies/{shared['study_id']}/simulations/..%2f..%2f/layers/a/mesh"]:
        assert c.get(API + path).status_code in (404, 422), path
    assert c.delete(f"{API}/studies/not-a-uuid").status_code in (404, 422)
    assert c.post(f"{API}/jobs/not-a-uuid/cancel").status_code in (404, 422)
    assert c.get(f"{API}/studies/{'1' * 8}-1111-4111-8111-{'1' * 12}").status_code == 404


def test_upload_cap_413(tmp_path):
    c = make_client(tmp_path, max_upload_mb=1)
    big = tmp_path / "big.bin"
    big.write_bytes(os.urandom(2 * (1 << 20)))
    r = upload(c, [big])
    assert r.status_code == 413 and "FDT_MAX_UPLOAD_MB" in r.json()["detail"]
    assert list((tmp_path / "data" / "studies").iterdir()) == []  # nothing left behind
    small = tmp_path / "small.bin"
    small.write_bytes(b"x" * 1000)
    assert upload(c, [small]).status_code == 202


def test_upload_requires_multipart_files(tmp_path):
    c = make_client(tmp_path)
    assert c.post(f"{API}/studies", json={"a": 1}).status_code == 415
    r = c.post(f"{API}/studies", files={"other": ("x.txt", b"abc")})
    assert r.status_code == 400


def test_token_auth(tmp_path, phantom_files):
    # ADAPTED: the shared FDT_API_TOKEN was removed; the same matrix now runs against real session tokens (Part B).
    c = make_client(tmp_path)
    anon = TestClient(c.app)
    assert anon.get(f"{API}/health").status_code == 200  # health is open
    assert anon.get(f"{API}/studies").status_code == 401
    assert anon.get(f"{API}/studies", headers={"Authorization": "Bearer wrong"}).status_code == 401
    tok = c.headers["Authorization"].split(" ", 1)[1]
    assert anon.get(f"{API}/studies", headers={"Authorization": "Basic " + tok}).status_code == 401
    h = {"Authorization": "Bearer " + tok}
    assert anon.get(f"{API}/studies", headers=h).status_code == 200
    assert upload(anon, [phantom_files["nifti"]]).status_code == 401
    r = upload(anon, [phantom_files["nifti"]], headers=h)
    assert r.status_code == 202
    assert anon.get(f"{API}/jobs/{r.json()['job_id']}").status_code == 401
    assert wait_job(anon, r.json()["job_id"], headers=h)["status"] == "succeeded"
    assert list((tmp_path / "data" / "studies").iterdir()) and True


def test_auth_is_required_by_default_and_demo_mode_is_explicit(tmp_path):
    # ADAPTED from test_token_off_by_default: open access exists only when FDT_AUTH_MODE=disabled is set explicitly.
    from fdt_api.config import Settings
    assert Settings(data_dir=tmp_path).auth_mode == "required" and Settings(data_dir=tmp_path).encryption == "required"
    c = make_client(tmp_path, auth_mode="disabled")
    assert c.get(f"{API}/studies").status_code == 200
    assert c.get(f"{API}/health").json()["auth"] == "disabled"


def test_delete_study_and_audit(tmp_path, phantom_files):
    # ADAPTED: the audit log is now the hash-chained table in the DB (records carry actor/role) instead of audit.log files.
    c = make_client(tmp_path)
    audit = c.app.state.audit
    sid, job = ingest(c, [phantom_files["nifti"]])
    assert job["status"] == "succeeded"
    c.get(f"{API}/studies/{sid}")
    l = layer(c.get(f"{API}/studies/{sid}").json(), "skin")
    c.get(f"{API}/studies/{sid}/layers/{l['id']}/mesh")
    recs = audit.records(study_id=sid)
    actions = [a["action"] for a in recs]
    assert "upload" in actions and "manifest_read" in actions and "mesh_download" in actions
    assert all({"ts", "action", "study_id", "remote", "actor_name", "role", "outcome"} <= set(a) for a in recs)
    assert "phantom" not in json.dumps(recs)  # no file names/contents in the log
    r = c.delete(f"{API}/studies/{sid}")
    assert r.status_code == 204
    assert c.get(f"{API}/studies/{sid}").status_code == 404
    assert c.delete(f"{API}/studies/{sid}").status_code == 404
    assert not (tmp_path / "data" / "studies" / sid).exists()
    last = audit.records(study_id=sid)[-1]
    assert last["action"] == "study_erased" and last["study_id"] == sid  # tombstone survives the deletion
    assert audit.verify()["ok"]
    assert sid not in [s["study_id"] for s in c.get(f"{API}/studies").json()]


def test_static_hosting_spa_fallback_and_docs(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>SPA</html>")
    (dist / "assets" / "a.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("nope")
    c = make_client(tmp_path, web_dist=dist)
    assert c.get("/").text == "<html>SPA</html>"
    assert c.get("/some/client/route").text == "<html>SPA</html>"
    assert c.get("/assets/a.js").text == "console.log(1)"
    assert "SPA" in c.get("/..%2fsecret.txt").text and "nope" not in c.get("/%2e%2e/secret.txt").text
    assert c.get("/api/v1/nope").status_code == 404 and "SPA" not in c.get("/api/v1/nope").text
    assert c.get("/api/docs").status_code == 200
    assert "content-security-policy" in c.get("/").headers
    assert c.get("/api/openapi.json").status_code == 200


def test_cors_dev_origin_only(tmp_path):
    c = make_client(tmp_path)
    ok = c.options(f"{API}/studies", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = c.options(f"{API}/studies", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers
