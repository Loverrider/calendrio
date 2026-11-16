"""Filesystem storage (``FDT_DATA_DIR``). Layout per docs/ARCHITECTURE.md section 5.

Originals are written once (0444) and verified by sha256; everything else is derived and re-creatable.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fdt_schema import StudyManifest

_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_BAD = re.compile(r'[<>:"|?*\\]')
_DRIVE = re.compile(r"^[A-Za-z]:")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


def sanitize_relpath(name: Optional[str], max_parts: int = 16) -> str:
    """Relative path made of safe components: no ``..``, no absolute prefix/drive, no control chars.
    Sub-directories of folder uploads are kept (DICOM grouping / archive layout); an empty result is ``unnamed``."""
    s = _CTRL.sub("", name or "").replace("\\", "/")
    s = _DRIVE.sub("", s)
    parts: list[str] = []
    for p in s.split("/"):
        p = _BAD.sub("_", p).strip()
        if p in ("", ".", ".."):
            continue
        parts.append(p[:200])
    parts = parts[-max_parts:]
    return "/".join(parts) if parts else "unnamed"


def flat_name(relpath: str) -> str:
    return relpath.replace("/", "__")[-150:]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json_atomic(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


class Store:
    def __init__(self, data_dir: Path):
        self.root = Path(data_dir).resolve()
        self.studies_dir = self.root / "studies"
        self.jobs_dir = self.root / "jobs"
        self.studies_dir.mkdir(parents=True, exist_ok=True)
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, threading.Lock] = {}
        self._glock = threading.Lock()
        self._audit_lock = threading.Lock()

    # ------------------------------------------------------------------ paths (ids are validated UUIDs)
    def study_dir(self, study_id: str) -> Path:
        uuid.UUID(study_id)  # raises ValueError for anything that is not a UUID: no traversal possible
        return self.studies_dir / str(uuid.UUID(study_id))

    def lock(self, study_id: str) -> threading.Lock:
        with self._glock:
            return self._locks.setdefault(study_id, threading.Lock())

    def exists(self, study_id: str) -> bool:
        return (self.study_dir(study_id) / "study.json").is_file()

    def create_study(self, study_id: str, job_id: str) -> Path:
        d = self.study_dir(study_id)
        (d / "originals").mkdir(parents=True)
        write_json_atomic(d / "study.json", {"study_id": study_id, "created_at": now_iso(),
                                             "ingestion_job_id": job_id})
        return d

    def study_meta(self, study_id: str) -> dict:
        return json.loads((self.study_dir(study_id) / "study.json").read_text())

    def manifest_path(self, study_id: str) -> Path:
        return self.study_dir(study_id) / "manifest.json"

    def read_manifest(self, study_id: str) -> Optional[StudyManifest]:
        p = self.manifest_path(study_id)
        if not p.is_file():
            return None
        return StudyManifest.model_validate_json(p.read_text(encoding="utf-8"))

    def write_manifest(self, manifest: StudyManifest) -> None:
        write_json_atomic(self.manifest_path(manifest.study_id), json.loads(manifest.model_dump_json()))

    def list_study_ids(self) -> list[str]:
        out = []
        for p in sorted(self.studies_dir.iterdir()):
            if (p / "study.json").is_file():
                out.append(p.name)
        return out

    def delete_study(self, study_id: str) -> None:
        """Filesystem deletion (unlink + rmtree). NOT a cryptographic secure erase: blocks may remain on the
        medium, in snapshots or in backups."""
        d = self.study_dir(study_id)

        for p in [d, *d.rglob("*")]:
            if p.is_dir() and not p.is_symlink():
                os.chmod(p, 0o700)  # originals are 0444 files; unlinking needs a writable directory
        shutil.rmtree(d)

    # ------------------------------------------------------------------ simulations
    def sim_dir(self, study_id: str, sim_id: str) -> Path:
        uuid.UUID(sim_id)
        return self.study_dir(study_id) / "simulations" / str(uuid.UUID(sim_id))

    # ------------------------------------------------------------------ audit
    def audit(self, action: str, study_id: Optional[str] = None, remote: Optional[str] = None, **ids: Any) -> None:
        """JSON line per event: timestamp, action, ids, remote address. Never file contents.
        Written to the study's ``audit.log`` and to the global ``audit.log`` (which survives study deletion)."""
        rec = {"ts": now_iso(), "action": action, "study_id": study_id, "remote": remote,
               **{k: v for k, v in ids.items() if v is not None}}
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        with self._audit_lock:
            try:
                with open(self.root / "audit.log", "a", encoding="utf-8") as f:
                    f.write(line)
                if study_id and (self.studies_dir / study_id).is_dir() and action != "study_deleted":
                    with open(self.studies_dir / study_id / "audit.log", "a", encoding="utf-8") as f:
                        f.write(line)
            except OSError:  # auditing must never break a request
                pass
