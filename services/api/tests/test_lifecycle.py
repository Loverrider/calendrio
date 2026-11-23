"""Crypto-erase, retention, key rotation, audit chain, de-identified export, legacy import, admin CLI."""
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pydicom
import pytest

from conftest import MASTER_KEY, PW, SHAPE, SPACING, as_user, anon, ingest, layer, make_client, wait_job
from fdt_api import admin, crypto, deident
from fdt_api.audit import Actor, AuditLog
from fdt_api.db import Database
from fdt_api.store import StudyErased
from fdt_ingestion import synthetic as syn

API = "/api/v1"
ROOT = Path(__file__).resolve().parents[3]
ADMIN_CLI = ROOT / "scripts" / "fdt_admin.py"


def cli(env_extra, *args, input_text=None):
    env = {**os.environ, **env_extra}
    return subprocess.run([sys.executable, str(ADMIN_CLI), *args], env=env, capture_output=True, text=True, timeout=120)


def cli_env(tmp_path, key=MASTER_KEY):
    return {"FDT_DATA_DIR": str(tmp_path / "data"), "FDT_MASTER_KEY": key}


# ====================================================================================== crypto-erase
def test_deletion_is_crypto_erase(tmp_path, phantom_files):
    c = make_client(tmp_path)
    sid, job = ingest(c, [phantom_files["nifti"]])
    store = c.app.state.store
    study_dir = tmp_path / "data" / "studies" / sid
    backup_ct = {p.relative_to(study_dir): p.read_bytes() for p in study_dir.rglob("*") if p.is_file()}  # e.g. an offline backup
    row = store.study_row(sid)
    wrapped = bytes(row["wrapped_key"])
    assert wrapped and row["encrypted"] == 1
    master = c.app.state.store.master
    dk = crypto.unwrap_key(master, wrapped, sid, row["master_kid"])  # what the master key can do BEFORE deletion
    assert crypto.decrypt_bytes(dk, backup_ct[Path("manifest.json.enc")])
    assert c.delete(f"{API}/studies/{sid}").status_code == 204
    after = store.study_row(sid)
    assert after["status"] == "deleted" and after["wrapped_key"] is None and after["key_id"] is None
    assert not study_dir.exists()
    with pytest.raises(StudyErased):
        store.data_key(sid)
    # the wrapped key is gone from the DB file and from the WAL: with the master key alone nothing can be decrypted any more
    for suffix in ("", "-wal"):
        f = Path(str(c.app.state.settings.database_path) + suffix)
        if f.exists():
            raw = f.read_bytes()
            assert wrapped not in raw and wrapped[12:40] not in raw
    # (honest limit) an operator who kept a copy of the wrapped key record in a BACKUP can still decrypt a ciphertext backup:
    assert crypto.decrypt_bytes(crypto.unwrap_key(master, wrapped, sid, row["master_kid"]), backup_ct[Path("manifest.json.enc")])
    rec = c.app.state.audit.records(study_id=sid)[-1]
    assert rec["action"] == "study_erased" and c.app.state.audit.verify()["ok"]


# ====================================================================================== retention
def test_retention_default_manual_and_sweeper(tmp_path, phantom_files):
    c = make_client(tmp_path, retention_days=30)
    sid, job = ingest(c, [phantom_files["nifti"]])
    ru = datetime.fromisoformat(c.app.state.store.study_row(sid)["retain_until"])
    assert abs((ru - datetime.now(timezone.utc) - timedelta(days=30)).total_seconds()) < 120
    listed = c.get(f"{API}/studies").json()[0]
    assert listed["retain_until"] == c.app.state.store.study_row(sid)["retain_until"]
    assert c.app.state.store.sweep_retention() == []  # not due
    other = as_user(c, "other1")
    assert other.put(f"{API}/studies/{sid}/retention", json={"retain_until": None}).status_code == 404
    assert c.put(f"{API}/studies/{sid}/retention", json={"retain_until": "garbage"}).status_code == 422
    r = c.put(f"{API}/studies/{sid}/retention", json={"retain_until": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()})
    assert r.status_code == 200
    erased = c.app.state.store.sweep_retention()
    assert erased == [sid]
    assert c.get(f"{API}/studies/{sid}").status_code == 404 and not (tmp_path / "data" / "studies" / sid).exists()
    rec = [a for a in c.app.state.audit.records() if a["action"] == "study_erased"][-1]
    assert rec["actor_name"] == "retention-sweeper" and "retention_expired" in rec["detail"]
    # unset = keep forever
    c2 = make_client(tmp_path / "keep")
    sid2, _ = ingest(c2, [phantom_files["nifti"]])
    assert c2.app.state.store.study_row(sid2)["retain_until"] is None and c2.app.state.store.sweep_retention() == []


def test_background_sweeper_thread_runs(tmp_path, phantom_files):
    c = make_client(tmp_path, retention_sweep_s=0.5)
    sid, _ = ingest(c, [phantom_files["nifti"]])
    c.put(f"{API}/studies/{sid}/retention", json={"retain_until": "2000-01-01T00:00:00Z"})
    import time
    t0 = time.time()
    while time.time() - t0 < 20 and c.app.state.store.study_row(sid)["status"] != "deleted":
        time.sleep(0.2)
    assert c.app.state.store.study_row(sid)["status"] == "deleted"


# ====================================================================================== key rotation
def test_master_key_rotation_rewraps_without_touching_data(tmp_path, phantom_files):
    c = make_client(tmp_path)
    sid, _ = ingest(c, [phantom_files["nifti"]])
    sid_b, _ = ingest(c, [phantom_files["nifti"]])
    sdir = tmp_path / "data" / "studies"
    before = {p: p.read_bytes() for p in sdir.rglob("*.enc")}
    old_manifest = c.get(f"{API}/studies/{sid}").json()
    import base64
    new_key = os.urandom(32)
    old_key = c.app.state.store.master
    res = admin.rotate_master_key(c.app.state.store.db, old_key, new_key)
    assert res["studies_rewrapped"] == 2 and res["old_kid"] != res["new_kid"]
    after = {p: p.read_bytes() for p in sdir.rglob("*.enc")}
    assert before == after  # data files untouched
    c.app.state.close()
    c_new = make_client(tmp_path, master_key_env=base64.b64encode(new_key).decode())  # restart with the new master key
    assert c_new.get(f"{API}/studies/{sid}").json() == old_manifest
    assert c_new.get(f"{API}/studies/{sid_b}").status_code == 200
    c_new.app.state.close()
    c_old = make_client(tmp_path)  # the OLD master key no longer works
    r = c_old.get(f"{API}/studies/{sid}")
    assert r.status_code == 500 and "integrity" in r.json()["detail"]
    with pytest.raises(ValueError):
        admin.rotate_master_key(c_old.app.state.store.db, old_key, new_key)  # rows are under the new key id now: refuses, no change


# ====================================================================================== audit chain
def test_audit_chain_detects_edit_delete_insert_and_truncation(tmp_path):
    def fresh(name):
        db = Database(tmp_path / name / "x.sqlite3")
        a = AuditLog(db)
        for i in range(6):
            a.log(Actor("u1", "alice", "clinician"), f"act{i}", study_id="s1", object_id=f"o{i}", remote="10.0.0.1", n=i)
        assert a.verify()["ok"]
        return db, a

    db, a = fresh("edit")
    db.run("UPDATE audit SET outcome='ok', action='act2-edited' WHERE seq=3")
    v = a.verify()
    assert not v["ok"] and any("seq 3" in p and "edited" in p for p in v["problems"])
    db, a = fresh("del")
    db.run("DELETE FROM audit WHERE seq=3")
    v = a.verify()
    assert not v["ok"] and any("gap" in p or "chain broken" in p for p in v["problems"])
    db, a = fresh("tail")
    head = a.verify()
    db.run("DELETE FROM audit WHERE seq>4")
    assert a.verify()["ok"], "tail truncation alone is invisible without an external anchor (documented limit)"
    v = a.verify(expect_seq=head["head_seq"], expect_hash=head["head_hash"])
    assert not v["ok"] and any("tail truncated" in p for p in v["problems"])
    db, a = fresh("hash")
    db.run("UPDATE audit SET hash=? WHERE seq=2", ("f" * 64,))
    assert not a.verify()["ok"]
    db, a = fresh("rewrite")  # attacker recomputes the hash of an edited row but not the following ones
    from fdt_api.audit import _digest, _FIELDS
    r = dict(db.one("SELECT * FROM audit WHERE seq=2"))
    r["action"] = "forged"
    db.run("UPDATE audit SET action='forged', hash=? WHERE seq=2", (_digest(r["prev_hash"], {k: r[k] for k in _FIELDS}),))
    v = a.verify()
    assert not v["ok"] and any("seq 3" in p for p in v["problems"])


def test_audit_records_actor_role_ids_outcome_and_never_payloads(tmp_path, phantom_files):
    c = make_client(tmp_path)
    sid, _ = ingest(c, [phantom_files["nifti"]])
    c.post(f"{API}/auth/login", json={"username": "clin", "password": "SECRET-PASSWORD-xyz"})
    anon(c).post(f"{API}/auth/login", json={"username": "clin", "password": "SECRET-PASSWORD-xyz"})
    recs = c.app.state.audit.records(limit=5000)
    blob = json.dumps(recs)
    assert "SECRET-PASSWORD" not in blob and "phantom" not in blob and "fdt_" not in blob
    up = next(r for r in recs if r["action"] == "upload")
    assert up["actor_name"] == "clin" and up["role"] == "clinician" and up["study_id"] == sid and up["outcome"] == "ok"
    assert up["remote"] and json.loads(up["detail"])["n_files"] == 1
    assert any(r["action"] == "login_failed" and r["outcome"] == "denied" for r in recs)
    assert c.app.state.audit.verify()["ok"]


# ====================================================================================== de-identified export
def _zip_of(resp):
    assert resp.status_code == 200, resp.text
    return zipfile.ZipFile(io.BytesIO(resp.content))


def test_export_contains_only_derived_phi_free_data(tmp_path, phantom_files):
    c = make_client(tmp_path)
    sid, _ = ingest(c, [phantom_files["nifti"]])
    z = _zip_of(c.get(f"{API}/studies/{sid}/export"))
    names = set(z.namelist())
    assert {"manifest.json", "DEIDENTIFICATION.md", "SHA256SUMS.json"} <= names
    assert any(n.startswith("layers/") and n.endswith(".glb") for n in names)
    assert any(n.startswith("labels/") and n.endswith(".nii.gz") for n in names)
    assert not any("original" in n for n in names)
    man = json.loads(z.read("manifest.json"))
    assert all(s["filename"].startswith("source-") for s in man["sources"])
    for n in names:
        if n.endswith((".json", ".md")):
            assert "phantom_ct" not in z.read(n).decode().lower()  # file names are scrubbed (the word "phantom" is legitimate in the SYNTHETIC flag)
    sums = json.loads(z.read("SHA256SUMS.json"))
    import hashlib
    assert all(hashlib.sha256(z.read(n)).hexdigest() == h for n, h in sums.items())
    md = z.read("DEIDENTIFICATION.md").decode().lower()
    assert "facial surface is identifying" in md
    assert "biometric" in md and "cannot be de-identified" in md and "not a certified" in md
    # access control + audit
    assert as_user(c, "viewer1", "viewer").get(f"{API}/studies/{sid}/export").status_code == 404  # not shared
    other = as_user(c, "other2")
    assert other.get(f"{API}/studies/{sid}/export").status_code == 404
    c.post(f"{API}/studies/{sid}/shares", json={"username": "viewer1", "permission": "read"})
    assert as_user(c, "viewer1", "viewer").get(f"{API}/studies/{sid}/export").status_code == 403  # viewer role may not export
    root = as_user(c, "root1", "admin")
    assert root.get(f"{API}/studies/{sid}/export").status_code == 200
    acts = [r["action"] for r in c.app.state.audit.records(study_id=sid)]
    assert "export" in acts and "admin:export" in acts
    assert c.get(f"{API}/studies/{sid}/export?include_originals=true").status_code == 422  # NIfTI original: cannot be de-identified
    assert list((tmp_path / "data" / "scratch").iterdir()) == []


def _phi_dicom_zip(tmp_path):
    vol, labels, geom = syn.make_head_phantom(shape_zyx=SHAPE, spacing=SPACING)
    d = tmp_path / "dcm"
    paths = syn.write_dicom_series(vol, geom, d, modality="CT")
    for p in paths[:3]:  # add a private block and nested PHI to a few instances
        ds = pydicom.dcmread(p)
        ds.add_new(0x00231001, "LO", "PRIVATE-PHI-TEXT")
        ds.save_as(p)
    z = tmp_path / "phi_dicom.zip"
    with zipfile.ZipFile(z, "w") as zf:
        for p in sorted(d.glob("*")):
            zf.write(p, f"DICOMDIR_{p.name}")
    return z, len(paths)


def test_export_with_deidentified_dicom_originals(tmp_path):
    z, n = _phi_dicom_zip(tmp_path)
    c = make_client(tmp_path)
    sid, job = ingest(c, [z])
    assert job["status"] == "succeeded"
    resp = c.get(f"{API}/studies/{sid}/export?include_originals=true")
    zf = _zip_of(resp)
    dcms = [x for x in zf.namelist() if x.startswith("originals_deidentified/") and x.endswith(".dcm")]
    assert len(dcms) == n
    blob = b"".join(zf.read(x) for x in dcms)
    for phi in (b"DOE^JANE", b"PHI-ID-998877", b"Fictional General Hospital", b"SMITH^JOHN", b"WILLIAMS", b"TECH^TOM", b"PRIVATE-PHI-TEXT",
                b"19700102", b"20230615"):
        assert phi not in blob, phi
    ds0 = pydicom.dcmread(io.BytesIO(zf.read(dcms[0])))
    assert str(ds0.PatientName) == "ANONYMOUS" and ds0.PatientIdentityRemoved == "YES"
    assert "PatientBirthDate" not in ds0 or not ds0.PatientBirthDate
    assert not any(e.tag.is_private for e in ds0)
    uids = {(pydicom.dcmread(io.BytesIO(zf.read(x))).StudyInstanceUID, pydicom.dcmread(io.BytesIO(zf.read(x))).FrameOfReferenceUID) for x in dcms}
    assert len(uids) == 1  # consistent remapping across the series
    orig = pydicom.dcmread(sorted((tmp_path / "dcm").glob("*"))[0])
    assert ds0.StudyInstanceUID != orig.StudyInstanceUID and ds0.StudyInstanceUID.startswith("2.25.")
    assert len({pydicom.dcmread(io.BytesIO(zf.read(x))).SOPInstanceUID for x in dcms}) == n
    assert ds0.SOPClassUID == orig.SOPClassUID  # SOP class is kept
    md = zf.read("DEIDENTIFICATION.md").decode()
    assert "included on request" in md and f"{n} instance(s)" in md


def test_deidentification_refuses_burned_in_annotations(tmp_path):
    vol, labels, geom = syn.make_head_phantom(shape_zyx=(16, 20, 16), spacing=(4, 4, 4))
    paths = syn.write_dicom_series(vol, geom, tmp_path / "d", modality="CT")
    ds = pydicom.dcmread(paths[0])
    m = deident.UidMapper()
    ds.BurnedInAnnotation = "YES"
    with pytest.raises(deident.DeidentificationRefused, match="BurnedInAnnotation=YES"):
        deident.deidentify_dataset(ds, m)
    ds = pydicom.dcmread(paths[0])
    ds.Modality = "US"  # unknown flag + modality that usually carries burned-in text
    with pytest.raises(deident.DeidentificationRefused, match="absent/unknown"):
        deident.deidentify_dataset(ds, m)
    ds = pydicom.dcmread(paths[0])
    ds.ImageType = ["DERIVED", "SECONDARY", "SCREEN SAVE"]
    with pytest.raises(deident.DeidentificationRefused):
        deident.deidentify_dataset(ds, m)
    ds = pydicom.dcmread(paths[0])
    ds.Modality = "US"
    ds.BurnedInAnnotation = "NO"  # explicitly declared clean: allowed
    deident.deidentify_dataset(ds, m)
    ds = pydicom.dcmread(paths[0])  # plain CT without the flag: allowed (CT does not usually carry text)
    deident.deidentify_dataset(ds, m)
    assert str(ds.PatientName) == "ANONYMOUS"


def test_deidentification_walks_sequences_and_uid_maps_are_independent(tmp_path):
    from pydicom.dataset import Dataset
    ds = Dataset()
    ds.Modality = "CT"
    ds.SOPClassUID = "1.2.840.10008.5.1.4.1.1.2"
    ds.SOPInstanceUID = "1.2.3.4"
    inner = Dataset()
    inner.ReferencedSOPInstanceUID = "1.2.3.4"
    inner.PatientName = "NESTED^PHI"
    inner.add_new(0x00291001, "LO", "NESTED-PRIVATE")
    ds.ReferencedImageSequence = [inner]
    m1, m2 = deident.UidMapper(), deident.UidMapper()
    deident.deidentify_dataset(ds, m1)
    item = ds.ReferencedImageSequence[0] if "ReferencedImageSequence" in ds else None
    # the sequence itself is in the remove list; if kept it must be scrubbed
    assert item is None
    assert m1("1.2.3.4") == m1("1.2.3.4") and m1("1.2.3.4") != m2("1.2.3.4") and m1("1.2.3.4").startswith("2.25.")
    ds2 = Dataset()
    ds2.Modality = "CT"
    ds2.SOPClassUID = "1.2.840.10008.5.1.4.1.1.2"
    ds2.SOPInstanceUID = "9.9.9"
    ds2.SourceImageSequence = [inner]
    deident.deidentify_dataset(ds2, deident.UidMapper())
    it = ds2.SourceImageSequence[0]
    assert str(it.PatientName) == "ANONYMOUS"
    assert not any(e.tag.is_private for e in it)
    assert it.ReferencedSOPInstanceUID != "1.2.3.4"


# ====================================================================================== legacy import
def test_migrate_legacy_data_dir(tmp_path):
    import hashlib
    from fdt_schema import StudyManifest
    data = tmp_path / "data"
    sid, jid = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
    sd = data / "studies" / sid
    (sd / "originals").mkdir(parents=True)
    payload = os.urandom(5000)
    sha = hashlib.sha256(payload).hexdigest()
    orig = sd / "originals" / f"{sha}_scan__x.bin"
    orig.write_bytes(payload)
    os.chmod(orig, 0o444)
    (sd / "study.json").write_text(json.dumps({"study_id": sid, "created_at": "2026-01-02T03:04:05+00:00", "ingestion_job_id": jid,
                                              "files": {orig.name: "scan/x.bin"}}))
    (sd / "manifest.json").write_text(StudyManifest(study_id=sid, created_at="2026-01-02T03:04:05+00:00").model_dump_json())
    (sd / "layers").mkdir()
    (sd / "layers" / "L.glb").write_bytes(b"glTF-legacy-layer-bytes")
    (sd / "audit.log").write_text('{"ts":"2026-01-02","action":"upload","study_id":"%s"}\n' % sid)
    (data / "jobs").mkdir()
    (data / "jobs" / f"{jid}.json").write_text(json.dumps({"job_id": jid, "kind": "ingestion", "status": "running", "progress": 0.3,
                                                          "stage": "x", "error": None, "result": None, "study_id": sid}))
    (data / "audit.log").write_text('{"ts":"2026-01-02","action":"upload","study_id":"%s","remote":"1.2.3.4"}\n' % sid)
    c = make_client(tmp_path)
    from fdt_api.legacy import migrate_legacy
    rep = migrate_legacy(c.app.state.store, "clin", c.app.state.auth)
    assert rep["studies"] == 1 and rep["jobs"] == 1 and rep["audit_records"] == 1 and rep["problems"] == []
    assert c.get(f"{API}/studies/{sid}").status_code == 200  # visible to the chosen owner
    assert as_user(c, "nosy1").get(f"{API}/studies/{sid}").status_code == 404
    store = c.app.state.store
    rec = store.study_meta(sid)["originals"][0]
    assert rec["relpath"] == "scan/x.bin" and b"".join(store.iter_chunks(sid, rec["file"])) == payload
    assert b"".join(store.iter_chunks(sid, "layers/L.glb")) == b"glTF-legacy-layer-bytes"
    left = [p.name for p in sd.rglob("*") if p.is_file() and not p.name.endswith(".enc")]
    assert left == [], left  # plaintext copies removed
    assert not (data / "jobs" / f"{jid}.json").exists() and (data / "audit.log.imported").exists()
    j = c.get(f"{API}/jobs/{jid}").json()
    assert j["status"] == "failed" and "interrupted" in j["error"]
    assert migrate_legacy(store, "clin", c.app.state.auth)["studies"] == 0  # idempotent
    assert store.audit.verify()["ok"]


# ====================================================================================== admin CLI
def test_admin_cli_end_to_end(tmp_path, phantom_files):
    env = cli_env(tmp_path)
    pwf = tmp_path / "pw"
    pwf.write_text(PW)
    assert cli(env, "gen-key").stdout.strip().endswith("=")
    r = cli(env, "create-user", "cliadmin", "--role", "admin", "--password-file", str(pwf))
    assert r.returncode == 0, r.stderr
    assert cli(env, "create-user", "cliadmin", "--role", "admin", "--password-file", str(pwf)).returncode == 2  # duplicate
    pwf.write_text("short")
    assert cli(env, "create-user", "weak1", "--password-file", str(pwf)).returncode == 2
    pwf.write_text(PW)
    assert cli(env, "create-user", "clidoc", "--role", "clinician", "--password-file", str(pwf)).returncode == 0
    out = cli(env, "list-users").stdout
    assert "cliadmin" in out and "admin" in out and "clidoc" in out and "clinician" in out
    assert cli(env, "set-role", "clidoc", "viewer").returncode == 0 and "viewer" in cli(env, "list-users").stdout
    pwf.write_text("a-brand-new-password-77")
    assert cli(env, "reset-password", "clidoc", "--password-file", str(pwf)).returncode == 0
    # the new account really logs in through the API with the reset password
    c = make_client(tmp_path, user="clidoc2")
    assert anon(c).post(f"{API}/auth/login", json={"username": "clidoc", "password": "a-brand-new-password-77"}).status_code == 200
    sid, job = ingest(c, [phantom_files["nifti"]])
    c.app.state.close()
    v = cli(env, "verify-audit")
    assert v.returncode == 0 and "audit chain OK" in v.stdout
    # export through the CLI
    out_zip = tmp_path / "exp.zip"
    r = cli(env, "export-study", sid, str(out_zip))
    assert r.returncode == 0, r.stderr
    assert "DEIDENTIFICATION.md" in zipfile.ZipFile(out_zip).namelist()
    # retention via CLI
    assert cli(env, "set-retention", sid, "2000-01-01T00:00:00+00:00").returncode == 0
    assert sid in json.loads(cli(env, "sweep-retention").stdout)["erased"]
    # key rotation through the CLI: needs the old key file and a new one
    sid2 = None
    c2 = make_client(tmp_path, user="clidoc2")
    sid2, _ = ingest(c2, [phantom_files["nifti"]])
    c2.app.state.close()
    import base64
    old_f, new_f = tmp_path / "old.key", tmp_path / "new.key"
    new_key = cli(env, "gen-key").stdout.strip()
    old_f.write_text(MASTER_KEY)
    new_f.write_text(new_key)
    r = cli(env, "rotate-key", "--old-key-file", str(old_f), "--new-key-file", str(new_f))
    assert r.returncode == 0 and json.loads(r.stdout.splitlines()[0])["studies_rewrapped"] == 1, r.stderr
    c3 = make_client(tmp_path, user="clidoc2", master_key_env=new_key)
    assert c3.get(f"{API}/studies/{sid2}").status_code == 200
    c3.app.state.close()
    # tamper with the audit table: verify-audit must fail (exit 1)
    db = sqlite3.connect(tmp_path / "data" / "fdt.sqlite3")
    db.execute("UPDATE audit SET action='forged' WHERE seq=2")
    db.commit()
    db.close()
    v = cli({"FDT_DATA_DIR": str(tmp_path / "data"), "FDT_MASTER_KEY": new_key}, "verify-audit")
    assert v.returncode == 1 and "edited" in v.stdout
    # actionable error without a key
    r = cli({"FDT_DATA_DIR": str(tmp_path / "data"), "FDT_MASTER_KEY": ""}, "sweep-retention")
    assert r.returncode == 2 and "gen-key" in r.stderr
