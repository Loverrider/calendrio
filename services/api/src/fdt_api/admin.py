"""Operations behind ``scripts/fdt_admin.py`` (kept importable so they are unit-tested)."""
from __future__ import annotations

import base64
import shutil
from pathlib import Path
from typing import Optional

from . import crypto
from .audit import Actor
from .config import Settings
from .db import Database
from .export import build_export
from .store import Store


def read_key_file(path: str | Path) -> bytes:
    try:
        key = base64.b64decode(Path(path).read_text().strip(), validate=True)
    except Exception:
        raise ValueError(f"{path}: not valid base64") from None
    if len(key) != 32:
        raise ValueError(f"{path}: master key must be exactly 32 bytes (base64), got {len(key)}")
    return key


def rotate_master_key(db: Database, old: bytes, new: bytes, actor: Optional[Actor] = None) -> dict:
    """Re-wrap every study's data key from ``old`` to ``new`` in ONE transaction (all-or-nothing). Data files are untouched.
    Afterwards the old master key can no longer unwrap anything; deployments must switch FDT_MASTER_KEY(_FILE) and restart."""
    if old == new:
        raise ValueError("old and new master keys are identical")
    n = 0
    old_kid, new_kid = crypto.master_kid(old), crypto.master_kid(new)
    with db.tx() as c:
        rows = c.execute("SELECT study_id, wrapped_key, master_kid FROM studies WHERE encrypted=1 AND wrapped_key IS NOT NULL").fetchall()
        for r in rows:
            if r["master_kid"] != old_kid:
                raise ValueError(f"study {r['study_id']} is wrapped under master key id {r['master_kid']}, not the supplied old key "
                                 f"({old_kid}); nothing was changed")
            dk = crypto.unwrap_key(old, r["wrapped_key"], r["study_id"], r["master_kid"])
            blob, kid = crypto.wrap_key(new, dk, r["study_id"])
            c.execute("UPDATE studies SET wrapped_key=?, master_kid=? WHERE study_id=?", (blob, kid, r["study_id"]))
            n += 1
    db.checkpoint_truncate()
    from .audit import AuditLog
    AuditLog(db).log(actor or Actor.system("fdt_admin"), "master_key_rotated", object_type="key", object_id=new_kid, studies=n,
                     old_kid=old_kid)
    return {"studies_rewrapped": n, "old_kid": old_kid, "new_kid": new_kid}


def export_study_cli(store: Store, study_id: str, out: Path, include_originals: bool = False) -> dict:
    work = store.new_scratch(f"req-cli-export-{study_id[:8]}")
    try:
        info = build_export(store, study_id, work, include_originals)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(info["path"], out)
        store.audit.log(Actor.system("fdt_admin"), "admin:export", study_id=study_id, object_type="study", object_id=study_id,
                        include_originals=include_originals)
        return {"path": str(out), "files": info["files"], "include_originals": include_originals}
    finally:
        shutil.rmtree(work, ignore_errors=True)
