"""Storage: study index in SQLite, study files on disk (encrypted per study), access control, erase, retention.

Layout under ``FDT_DATA_DIR`` (see docs/modules/platform.md)::

    fdt.sqlite3                    users, sessions, studies index, jobs, audit (plaintext SQLite; NO study content)
    studies/<study_id>/            0700
        originals/orig-<hex>.enc   uploaded files, encrypted, chmod 0400, immutable; sha256 of the plaintext in study.json
        study.json.enc             names/sha256 of originals (file names can contain PHI -> encrypted)
        manifest.json.enc          StudyManifest
        layers/<id>.glb.enc  labels/<id>.nii.gz.enc  simulations/<sim>/{summary.json,layers/<id>.glb}.enc
        logs/<job_id>/<seq>.log.enc
    scratch/                       per-job private plaintext temp dirs (0700), removed at job end, swept at startup

A *logical* path (``layers/<id>.glb``) maps to ``<physical>.enc`` for encrypted studies and to itself for studies
created with ``FDT_ENCRYPTION=disabled``.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, BinaryIO, Iterator, Optional

from fdt_schema import StudyManifest

from . import crypto
from .audit import Actor, AuditLog
from .auth import Principal
from .config import ConfigError, Settings
from .db import Database

_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_BAD = re.compile(r'[<>:"|?*\\]')
_DRIVE = re.compile(r"^[A-Za-z]:")
ENC = ".enc"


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


class StudyNotFound(Exception):
    """No such study OR the principal may not see it: the API maps both to 404 (no existence leak)."""


class StudyForbidden(Exception):
    """The principal can see the study but its role/grant does not allow this action (API: 403)."""


class StudyErased(Exception):
    """The data key was destroyed (crypto-erase)."""


def _safe_rel(rel: str) -> str:
    parts = rel.replace("\\", "/").split("/")
    if not rel or rel.startswith("/") or any(p in ("", ".", "..") or "\x00" in p for p in parts):
        raise ValueError(f"unsafe logical path {rel!r}")
    return "/".join(parts)


def _storage_path(path: Path) -> Path:
    if os.name != "nt":
        return path
    prefix = "\\\\?\\"
    value = str(path)
    if value.startswith(prefix):
        return path
    if value.startswith("\\\\"):
        return Path(prefix + "UNC\\" + value[2:])
    return Path(prefix + value)


class _Sink:
    """Atomic writer for one stored file (encrypting when the study is encrypted)."""

    def __init__(self, final: Path, dk: Optional[crypto.DataKey], mode: int = 0o600):
        self.final, self.mode = final, mode
        final.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.tmp = final.with_name(f".incoming-{uuid.uuid4().hex}")
        fd = os.open(self.tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        self._fh: BinaryIO = os.fdopen(fd, "wb")
        self._w = crypto.EncryptWriter(self._fh, dk) if dk is not None else None
        self.size = 0

    def write(self, data: bytes) -> int:
        self.size += len(data)
        return (self._w or self._fh).write(data)

    def commit(self) -> None:
        if self._w:
            self._w.close()
        self._fh.flush()
        os.fsync(self._fh.fileno())
        self._fh.close()
        os.chmod(self.tmp, self.mode)
        os.replace(self.tmp, self.final)

    def abort(self) -> None:
        try:
            self._fh.close()
        finally:
            try:
                self.tmp.unlink()
            except OSError:
                pass


class Store:
    def __init__(self, settings: "Settings | str | Path", db: Optional[Database] = None):
        if isinstance(settings, (str, Path)):  # legacy call style Store(data_dir): plain, no key needed
            settings = Settings(data_dir=Path(settings), encryption="disabled")
        self.st = settings
        self.root = Path(settings.data_dir).resolve()
        self.studies_dir = _storage_path(self.root / "studies")
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.root, 0o700)
        self.studies_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.scratch_root = Path(settings.scratch_path)
        self.scratch_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = db or Database(settings.database_path)
        self.audit = AuditLog(self.db)
        self.master: Optional[bytes] = None
        if settings.encryption == "required":
            self.master = settings.load_master_key()
        elif settings.master_key_env or settings.master_key_file:
            try:
                self.master = settings.load_master_key()  # needed to read studies created while encryption was on
            except ConfigError:
                self.master = None
        self._dk_cache: dict[str, Optional[crypto.DataKey]] = {}

    # ------------------------------------------------------------------ study rows
    def study_dir(self, study_id: str) -> Path:
        return self.studies_dir / str(uuid.UUID(study_id))  # ValueError for non-UUIDs: no traversal possible

    def study_row(self, study_id: str) -> Optional[dict]:
        r = self.db.one("SELECT * FROM studies WHERE study_id=?", (str(uuid.UUID(study_id)),))
        return dict(r) if r else None

    def exists(self, study_id: str) -> bool:
        r = self.study_row(study_id)
        return bool(r) and r["status"] not in ("deleting", "deleted") and bool(r["published"])

    def create_study(self, owner_id: str, study_id: Optional[str] = None, *, job_id: Optional[str] = None,
                     parent_id: Optional[str] = None, published: bool = True, retain_until: Optional[str] = None) -> str:
        sid = study_id or new_id()
        encrypted = self.st.encryption == "required"
        wrapped, kid, key_id = None, None, None
        if encrypted:
            assert self.master is not None
            dk = crypto.DataKey.new()
            wrapped, kid = crypto.wrap_key(self.master, dk, sid)
            key_id = dk.kid.hex()
            self._dk_cache[sid] = dk
        retain = retain_until
        if retain is None and self.st.retention_days:
            retain = (datetime.now(timezone.utc) + timedelta(days=self.st.retention_days)).isoformat()
        with self.db.tx() as c:
            c.execute("INSERT INTO studies(study_id,owner_id,created_at,status,retain_until,encrypted,wrapped_key,master_kid,"
                      "key_id,ingestion_job_id,parent_study_id,published) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      (sid, owner_id, now_iso(), "uploading", retain, 1 if encrypted else 0, wrapped, kid, key_id, job_id,
                       parent_id, 1 if published else 0))
        d = self.study_dir(sid)
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        (d / "originals").mkdir(exist_ok=True, mode=0o700)
        return sid

    def set_status(self, study_id: str, status: str, **cols: Any) -> None:
        sets = ", ".join(["status=?"] + [f"{k}=?" for k in cols])
        self.db.run(f"UPDATE studies SET {sets} WHERE study_id=?", (status, *cols.values(), study_id))

    def data_key(self, study_id: str) -> Optional[crypto.DataKey]:
        sid = str(uuid.UUID(study_id))
        if sid in self._dk_cache:
            return self._dk_cache[sid]
        row = self.study_row(sid)
        if row is None:
            raise StudyNotFound(sid)
        if not row["encrypted"]:
            self._dk_cache[sid] = None
            return None
        if row["wrapped_key"] is None:
            raise StudyErased(sid)
        if self.master is None:
            raise ConfigError("this study is encrypted but no master key is configured (FDT_MASTER_KEY / FDT_MASTER_KEY_FILE)")
        dk = crypto.unwrap_key(self.master, row["wrapped_key"], sid, row["master_kid"])
        self._dk_cache[sid] = dk
        return dk

    # ------------------------------------------------------------------ files (logical paths)
    def phys(self, study_id: str, rel: str) -> Path:
        rel = _safe_rel(rel)
        enc = bool(self.study_row(study_id)["encrypted"])
        return self.study_dir(study_id) / (rel + ENC if enc else rel)

    def _final_path(self, study_id: str, rel: str) -> Path:
        return self.phys(study_id, rel)

    def open_sink(self, study_id: str, rel: str, mode: int = 0o600) -> _Sink:
        return _Sink(self._final_path(study_id, rel), self.data_key(study_id), mode)

    def put_bytes(self, study_id: str, rel: str, data: bytes, mode: int = 0o600) -> None:
        s = self.open_sink(study_id, rel, mode)
        try:
            s.write(data)
            s.commit()
        except BaseException:
            s.abort()
            raise

    def put_json(self, study_id: str, rel: str, obj: Any) -> None:
        self.put_bytes(study_id, rel, json.dumps(obj, indent=1, ensure_ascii=False).encode("utf-8"))

    def put_file(self, study_id: str, rel: str, src: Path, mode: int = 0o600) -> int:
        s = self.open_sink(study_id, rel, mode)
        try:
            with open(src, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    s.write(chunk)
            s.commit()
            return s.size
        except BaseException:
            s.abort()
            raise

    def has_file(self, study_id: str, rel: str) -> bool:
        return self.phys(study_id, rel).is_file()

    def iter_chunks(self, study_id: str, rel: str) -> Iterator[bytes]:
        return iter(crypto.iter_file_chunks(self.phys(study_id, rel), self.data_key(study_id)))  # type: ignore[arg-type]

    def read_bytes(self, study_id: str, rel: str) -> bytes:
        return b"".join(self.iter_chunks(study_id, rel))

    def read_json(self, study_id: str, rel: str) -> Any:
        return json.loads(self.read_bytes(study_id, rel).decode("utf-8"))

    def get_to(self, study_id: str, rel: str, dest: Path) -> str:
        """Decrypt a stored file into ``dest`` (which must be inside a private scratch dir). Returns the sha256 of the plaintext."""
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        h = hashlib.sha256()
        fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out:
            for chunk in self.iter_chunks(study_id, rel):
                h.update(chunk)
                out.write(chunk)
        return h.hexdigest()

    def plain_size(self, study_id: str, rel: str) -> int:
        p = self.phys(study_id, rel)
        return crypto.plaintext_size(p) if self.study_row(study_id)["encrypted"] else p.stat().st_size

    def verify_stored(self, study_id: str, rel: str) -> None:
        """Authenticate the whole file (raises crypto.IntegrityError) without keeping any plaintext."""
        if self.study_row(study_id)["encrypted"]:
            crypto.verify_file(self.phys(study_id, rel), self.data_key(study_id))  # type: ignore[arg-type]

    def remove_file(self, study_id: str, rel: str) -> None:
        p = self.phys(study_id, rel)
        try:
            os.chmod(p, 0o600)
            p.unlink()
        except FileNotFoundError:
            pass

    def remove_tree(self, study_id: str, rel: str) -> None:
        d = self.study_dir(study_id) / _safe_rel(rel)
        if d.exists():
            _rmtree(d)

    def rename_tree(self, study_id: str, old: str, new: str) -> None:
        d = self.study_dir(study_id)
        os.replace(d / _safe_rel(old), d / _safe_rel(new))

    def list_files(self, study_id: str, prefix: str) -> list[str]:
        """Logical names of the stored files under ``prefix``."""
        d = self.study_dir(study_id) / _safe_rel(prefix)
        if not d.is_dir():
            return []
        enc = bool(self.study_row(study_id)["encrypted"])
        out = []
        for p in sorted(d.rglob("*")):
            if p.is_file() and not p.name.startswith(".incoming-"):
                rel = p.relative_to(self.study_dir(study_id)).as_posix()
                out.append(rel[: -len(ENC)] if enc and rel.endswith(ENC) else rel)
        return out

    # ------------------------------------------------------------------ study.json / manifest
    def study_meta(self, study_id: str) -> dict:
        return self.read_json(study_id, "study.json")

    def write_study_meta(self, study_id: str, meta: dict) -> None:
        self.put_json(study_id, "study.json", meta)

    def read_manifest(self, study_id: str) -> Optional[StudyManifest]:
        if not self.has_file(study_id, "manifest.json"):
            return None
        return StudyManifest.model_validate_json(self.read_bytes(study_id, "manifest.json"))

    def write_manifest(self, manifest: StudyManifest) -> None:
        self.put_bytes(manifest.study_id, "manifest.json", manifest.model_dump_json().encode("utf-8"))

    def sim_rel(self, sim_id: str) -> str:
        return f"simulations/{uuid.UUID(sim_id)}"

    # ------------------------------------------------------------------ access control
    def access_level(self, study_id: str, p: Principal) -> Optional[str]:
        """``owner`` | ``write`` | ``read`` | ``admin`` | None. Viewers never get more than ``read``."""
        row = self.study_row(study_id)
        if row is None or row["status"] in ("deleting", "deleted") or not row["published"]:
            return None
        if row["owner_id"] == p.user_id:
            return "owner" if p.can_write else "read"
        sh = self.db.one("SELECT permission FROM study_shares WHERE study_id=? AND user_id=?", (row["study_id"], p.user_id))
        if sh is not None:
            return "write" if (sh["permission"] == "write" and p.can_write) else "read"
        if p.is_admin:
            return "admin"
        return None

    def require(self, study_id: str, p: Principal, need: str = "read") -> tuple[dict, str]:
        """need: read | write (simulate) | delete | manage (share/retention) | export. Raises StudyNotFound."""
        try:
            lvl = self.access_level(study_id, p)
        except ValueError:
            raise StudyNotFound(study_id) from None
        ok = {
            "read": lvl in ("owner", "write", "read", "admin"),
            "export": lvl in ("owner", "write", "read", "admin") and p.can_write,
            "write": lvl in ("owner", "write"),
            "delete": lvl in ("owner", "admin"),
            "manage": lvl in ("owner", "admin"),
        }[need]
        if lvl is None:
            raise StudyNotFound(study_id)
        if not ok:
            raise StudyForbidden(f"{need} is not allowed with {lvl} access" + ("" if p.can_write else " (viewer role)"))
        return self.study_row(study_id), lvl  # type: ignore[return-value]

    def list_studies(self, p: Principal) -> list[dict]:
        if p.is_admin:
            rows = self.db.all("SELECT s.*, u.username owner_name FROM studies s JOIN users u ON u.id=s.owner_id "
                               "WHERE s.status NOT IN ('deleting','deleted') AND s.published=1 ORDER BY s.created_at DESC")
        else:
            rows = self.db.all(
                "SELECT s.*, u.username owner_name FROM studies s JOIN users u ON u.id=s.owner_id WHERE s.status NOT IN ('deleting','deleted') AND s.published=1 AND "
                "(s.owner_id=? OR s.study_id IN (SELECT study_id FROM study_shares WHERE user_id=?)) ORDER BY s.created_at DESC",
                (p.user_id, p.user_id))
        out = []
        for r in rows:
            r = dict(r)
            status = r["status"]
            if status in ("uploading", "processing"):
                j = self.db.one("SELECT status FROM jobs WHERE job_id=?", (r["ingestion_job_id"],)) if r["ingestion_job_id"] else None
                status = "processing" if (j and j["status"] in ("queued", "running")) or status == "uploading" else \
                    ("ready" if j and j["status"] == "succeeded" else "failed")
            out.append({"study_id": r["study_id"], "created_at": r["created_at"], "n_sources": r["n_sources"],
                        "n_layers": r["n_layers"], "status": status, "access": self.access_level(r["study_id"], p),
                        "owner": r["owner_name"], "retain_until": r["retain_until"],
                        "parent_study_id": r["parent_study_id"]})
        return out

    # ------------------------------------------------------------------ derived studies (staged, then published atomically)
    def publish_study(self, study_id: str, *, n_sources: int, n_layers: int, inherit_shares_from: Optional[str] = None) -> None:
        """ONE transaction makes a staged study visible: status ready + shares copied from the parent. Before it, the study
        does not exist for anybody (list/access/exists all require published=1)."""
        with self.db.tx() as c:
            c.execute("UPDATE studies SET published=1, status='ready', n_sources=?, n_layers=? WHERE study_id=? AND status='uploading'",
                      (n_sources, n_layers, study_id))
            if inherit_shares_from:
                c.execute("INSERT OR IGNORE INTO study_shares(study_id,user_id,permission,granted_by,created_at) "
                          "SELECT ?, user_id, permission, granted_by, ? FROM study_shares WHERE study_id=?",
                          (study_id, now_iso(), inherit_shares_from))

    def sweep_unpublished(self) -> list[str]:
        """Crypto-erase staged derived studies whose registration job is no longer queued/running (crash, cancel, failure)."""
        out = []
        for r in self.db.all("SELECT study_id, ingestion_job_id FROM studies WHERE published=0 AND status NOT IN ('deleted','deleting')"):
            j = self.db.one("SELECT status FROM jobs WHERE job_id=?", (r["ingestion_job_id"],)) if r["ingestion_job_id"] else None
            if j is None or j["status"] not in ("queued", "running"):
                if self.erase_study(r["study_id"], Actor.system("sweeper"), reason="unpublished_derived_study", wait_jobs_s=0):
                    out.append(r["study_id"])
        return out

    # ------------------------------------------------------------------ sharing / retention
    def share(self, study_id: str, user_id: str, permission: str, granted_by: str) -> None:
        if permission not in ("read", "write"):
            raise ValueError("permission must be 'read' or 'write'")
        with self.db.tx() as c:
            c.execute("INSERT INTO study_shares(study_id,user_id,permission,granted_by,created_at) VALUES(?,?,?,?,?) "
                      "ON CONFLICT(study_id,user_id) DO UPDATE SET permission=excluded.permission, granted_by=excluded.granted_by",
                      (study_id, user_id, permission, granted_by, now_iso()))

    def unshare(self, study_id: str, user_id: str) -> bool:
        return self.db.run("DELETE FROM study_shares WHERE study_id=? AND user_id=?", (study_id, user_id)) > 0

    def shares(self, study_id: str) -> list[dict]:
        return [dict(r) for r in self.db.all(
            "SELECT s.user_id, u.username, s.permission, s.created_at FROM study_shares s JOIN users u ON u.id=s.user_id "
            "WHERE s.study_id=? ORDER BY u.username", (study_id,))]

    def set_retention(self, study_id: str, until: Optional[str]) -> None:
        self.db.run("UPDATE studies SET retain_until=? WHERE study_id=?", (until, study_id))

    # ------------------------------------------------------------------ erase (crypto-erase)
    def erase_study(self, study_id: str, actor: Optional[Actor], *, reason: str = "delete", remote: Optional[str] = None,
                    wait_jobs_s: float = 30.0) -> bool:
        """Crypto-erase: block access, stop jobs, DESTROY the wrapped data key, delete the files, tombstone in audit.
        Returns False if the study does not exist. See docs/SECURITY.md for what this does and does not guarantee."""
        sid = str(uuid.UUID(study_id))
        row = self.study_row(sid)
        if row is None or row["status"] == "deleted":
            return False
        self.set_status(sid, "deleting")
        self.db.run("UPDATE jobs SET cancel_requested=1 WHERE study_id=? AND status='running'", (sid,))
        self.db.run("UPDATE jobs SET status='cancelled', stage='cancelled (study deleted)', finished_at=?, updated_at=? "
                    "WHERE study_id=? AND status='queued'", (now_iso(), now_iso(), sid))
        t0 = time.time()
        while time.time() - t0 < wait_jobs_s and self.db.one(
                "SELECT 1 FROM jobs WHERE study_id=? AND status='running'", (sid,)):
            time.sleep(0.1)
        with self.db.tx() as c:  # key destruction first: from here on the ciphertext is unreadable
            c.execute("UPDATE studies SET wrapped_key=NULL, key_id=NULL, status='deleted', deleted_at=?, retain_until=NULL, "
                      "ingestion_job_id=NULL, n_sources=0, n_layers=0 WHERE study_id=?", (now_iso(), sid))
            c.execute("DELETE FROM study_shares WHERE study_id=?", (sid,))
            c.execute("DELETE FROM jobs WHERE study_id=?", (sid,))
        self._dk_cache.pop(sid, None)
        d = self.study_dir(sid)
        if d.exists():
            _rmtree(d)
        self.db.checkpoint_truncate()  # drop old page images (incl. the wrapped key) from the WAL file
        self.audit.log(actor, "study_erased", study_id=sid, object_type="study", object_id=sid, remote=remote, reason=reason)
        return True

    def sweep_retention(self, actor: Optional[Actor] = None, now: Optional[datetime] = None) -> list[str]:
        now = now or datetime.now(timezone.utc)
        rows = self.db.all("SELECT study_id FROM studies WHERE retain_until IS NOT NULL AND status NOT IN ('deleted','deleting')")
        erased = []
        for r in rows:
            ru = self.db.one("SELECT retain_until FROM studies WHERE study_id=?", (r["study_id"],))["retain_until"]
            try:
                due = datetime.fromisoformat(ru) <= now
            except (TypeError, ValueError):
                continue
            if due and self.erase_study(r["study_id"], actor or Actor.system("retention-sweeper"), reason="retention_expired"):
                erased.append(r["study_id"])
        return erased

    # ------------------------------------------------------------------ scratch (plaintext lives only here)
    def new_scratch(self, name: Optional[str] = None) -> Path:
        d = self.scratch_root / (name or f"tmp-{uuid.uuid4().hex}")
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(d, 0o700)
        return d

    @contextmanager
    def request_scratch(self) -> Iterator[Path]:
        d = self.new_scratch(f"req-{uuid.uuid4().hex}")
        try:
            yield d
        finally:
            _rmtree(d)

    def sweep_scratch(self) -> int:
        """Remove scratch dirs of jobs that are not running (startup / reaper). Request temp dirs older than 1 h too."""
        n = 0
        running = {r["job_id"] for r in self.db.all("SELECT job_id FROM jobs WHERE status='running'")}
        for p in self.scratch_root.iterdir():
            if p.name.startswith("job-") and p.name[4:] in running:
                continue
            if p.name.startswith("req-") and time.time() - p.stat().st_mtime < 3600:
                continue
            if p.name.startswith("job-") or p.name.startswith("req-") or p.name.startswith("tmp-"):
                _rmtree(p)
                n += 1
        return n

    def close(self) -> None:
        self.db.close()


def _rmtree(d: Path) -> None:
    for p in [d, *d.rglob("*")]:
        try:
            if p.is_dir() and not p.is_symlink():
                os.chmod(p, 0o700)
        except OSError:
            pass

    def retry_read_only(function, path, error) -> None:
        # On Windows an immutable original cannot be unlinked until its read-only flag is cleared.
        if os.name == "nt" and function is os.unlink and isinstance(error[1], PermissionError) and not os.path.islink(path):
            try:
                if not os.stat(path, follow_symlinks=False).st_mode & stat.S_IWRITE:
                    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
                    function(path)
            except OSError:
                pass

    shutil.rmtree(d, onerror=retry_read_only)
