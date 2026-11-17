"""One-off importer for a ``FDT_DATA_DIR`` created by the pre-v0.2 code (plaintext studies, ``jobs/*.json``, ``audit.log``).

For every legacy study: register it in the DB under the given owner, copy every file into the (encrypted) layout, verify
the originals against the sha256 in their file names, then delete the plaintext copies. Idempotent: studies that already have
a DB row are skipped. NOTE: deleting plaintext files is an ordinary unlink (see docs/SECURITY.md on remanence).
"""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from pathlib import Path
from typing import Optional

from .audit import Actor
from .store import Store, _rmtree, now_iso


def _is_legacy_study(d: Path) -> bool:
    try:
        uuid.UUID(d.name)
        return (d / "study.json").is_file() and json.loads((d / "study.json").read_text()).get("study_id") == d.name
    except Exception:
        return False


def migrate_legacy(store: Store, owner_username: str, auth, delete_plaintext: bool = True) -> dict:
    owner = auth.user_by_name(owner_username)
    if owner is None:
        raise ValueError(f"owner user {owner_username!r} does not exist (create it first with `fdt_admin.py create-user`)")
    rep = {"studies": 0, "skipped": 0, "files": 0, "jobs": 0, "audit_records": 0, "problems": []}
    actor = Actor.system("legacy-import")
    for d in sorted(store.studies_dir.iterdir()):
        if not d.is_dir() or not _is_legacy_study(d) or store.study_row(d.name) is not None:
            if d.is_dir() and store.study_row(d.name) is not None:
                rep["skipped"] += 1
            continue
        sid = d.name
        old = json.loads((d / "study.json").read_text())
        names = old.get("files", {})
        # read everything first (in plaintext mode the new files may overwrite the old ones)
        originals = []
        for p in sorted((d / "originals").glob("*")) if (d / "originals").is_dir() else []:
            if not p.is_file():
                continue
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest() != p.name.split("_", 1)[0]:
                rep["problems"].append(f"{sid}: original {p.name[:12]}... does not match its sha256 (imported anyway, flagged)")
            originals.append((p, h.hexdigest(), names.get(p.name) or p.name.split("_", 1)[-1]))
        plain_files = [(p, p.relative_to(d).as_posix()) for sub in ("layers", "labels", "simulations")
                       for p in sorted((d / sub).rglob("*")) if (d / sub).is_dir() and p.is_file()]
        manifest_bytes = (d / "manifest.json").read_bytes() if (d / "manifest.json").is_file() else None
        store.create_study(owner["id"], study_id=sid, job_id=old.get("ingestion_job_id"))
        recs = []
        for p, sha, rel in originals:
            logical = f"originals/orig-{uuid.uuid4().hex}"
            store.put_file(sid, logical, p, mode=0o400)
            got = hashlib.sha256(b"".join(store.iter_chunks(sid, logical))).hexdigest()
            if got != sha:
                raise RuntimeError(f"{sid}: re-encrypted original does not verify")
            recs.append({"file": logical, "sha256": sha, "size": p.stat().st_size, "relpath": rel})
            rep["files"] += 1
        store.write_study_meta(sid, {"study_id": sid, "created_at": old.get("created_at", now_iso()),
                                     "ingestion_job_id": old.get("ingestion_job_id"), "originals": recs,
                                     "files": {r["file"]: r["relpath"] for r in recs}, "imported_from_legacy": True})
        if store.st.encryption == "required":
            for p, rel in plain_files:
                store.put_file(sid, rel, p)
                rep["files"] += 1
        if manifest_bytes is not None:
            store.put_bytes(sid, "manifest.json", manifest_bytes)
            mf = json.loads(manifest_bytes)
            store.set_status(sid, "ready", n_sources=len(mf.get("sources", [])), n_layers=len(mf.get("layers", [])))
        else:
            store.set_status(sid, "failed")
        if delete_plaintext:
            keep = {store.phys(sid, "study.json"), store.phys(sid, "manifest.json")}
            for p, _sha, _rel in originals:
                os.chmod(p, 0o600)
                p.unlink()
            if store.st.encryption == "required":
                for sub in ("layers", "labels", "simulations"):
                    if (d / sub).exists():
                        enc_sub = [x for x in (d / sub).rglob("*") if x.is_file() and not x.name.endswith(".enc")]
                        for x in enc_sub:
                            os.chmod(x, 0o600)
                            x.unlink()
                for x in ("study.json", "manifest.json", "audit.log"):
                    if (d / x).is_file() and (d / x) not in keep:
                        (d / x).unlink()
            elif (d / "audit.log").is_file():
                (d / "audit.log").unlink()
        store.audit.log(actor, "legacy_study_imported", study_id=sid, object_type="study", object_id=sid, files=rep["files"])
        rep["studies"] += 1
    # jobs
    jd = store.root / "jobs"
    if jd.is_dir():
        for p in sorted(jd.glob("*.json")):
            try:
                r = json.loads(p.read_text())
                jid = str(uuid.UUID(r["job_id"]))
            except Exception:
                continue
            if store.db.one("SELECT 1 FROM jobs WHERE job_id=?", (jid,)):
                continue
            status = r.get("status", "failed")
            err = r.get("error")
            if status in ("queued", "running"):
                status, err = "failed", "interrupted by restart (legacy job record)"
            sid = r.get("study_id")
            sid = sid if sid and store.study_row(sid) is not None else None
            store.db.run("INSERT INTO jobs(job_id,kind,status,progress,stage,error,result_json,study_id,owner_id,created_at,updated_at,"
                         "max_attempts) VALUES(?,?,?,?,?,?,?,?,?,?,?,1)",
                         (jid, r.get("kind", "ingestion"), status, float(r.get("progress", 0)), r.get("stage", status), err,
                          json.dumps(r["result"]) if r.get("result") else None, sid, owner["id"], r.get("created_at", now_iso()),
                          r.get("updated_at", now_iso())))
            rep["jobs"] += 1
            if delete_plaintext:
                p.unlink()
    ga = store.root / "audit.log"
    if ga.is_file():
        for line in ga.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            store.audit.log(actor, "legacy:" + str(r.get("action", "?"))[:40], study_id=r.get("study_id"), object_type="legacy",
                            remote=r.get("remote"), legacy_ts=r.get("ts"), job_id=r.get("job_id"), simulation_id=r.get("simulation_id"))
            rep["audit_records"] += 1
        ga.rename(store.root / "audit.log.imported")
    return rep
