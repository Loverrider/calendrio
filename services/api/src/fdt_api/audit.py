"""Tamper-evident audit log: rows in SQLite chained by SHA-256 (each row stores the hash of the previous one).

Records: actor, role, action, object ids, outcome, remote address, and a tiny ``detail`` object of counters/ids.
NEVER payloads, file names, file contents, passwords or tokens.

Detects: edited rows (hash mismatch), deleted/inserted rows in the middle (prev_hash/seq mismatch).
Does NOT detect: deletion of the newest rows (truncation of the tail) unless the operator has recorded the head
(``seq`` + ``hash``, printed by ``verify``) elsewhere and passes it back with ``--expect-seq/--expect-hash``.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Optional

from .db import Database

GENESIS = "0" * 64
_FIELDS = ("seq", "ts", "actor_id", "actor_name", "role", "action", "object_type", "object_id", "study_id", "outcome",
           "remote", "detail")


def _digest(prev: str, rec: dict) -> str:
    body = json.dumps([rec[k] for k in _FIELDS], ensure_ascii=False, separators=(",", ":"), sort_keys=False)
    return hashlib.sha256((prev + "|" + body).encode("utf-8")).hexdigest()


class Actor:
    """Who did it. ``system`` actors (retention sweeper, CLI) have no user id."""

    def __init__(self, user_id: Optional[str], name: str, role: str):
        self.user_id, self.name, self.role = user_id, name, role

    @staticmethod
    def system(name: str = "system") -> "Actor":
        return Actor(None, name, "system")


class AuditLog:
    def __init__(self, db: Database):
        self.db = db

    def log(self, actor: Optional[Actor], action: str, *, outcome: str = "ok", study_id: Optional[str] = None,
            object_type: Optional[str] = None, object_id: Optional[str] = None, remote: Optional[str] = None,
            **detail: Any) -> int:
        actor = actor or Actor.system()
        detail = {k: v for k, v in detail.items() if v is not None}
        ts = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with self.db.tx() as c:
            last = c.execute("SELECT seq, hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            prev = last["hash"] if last else GENESIS
            seq = (last["seq"] + 1) if last else 1
            rec = {"seq": seq, "ts": ts, "actor_id": actor.user_id, "actor_name": actor.name, "role": actor.role,
                   "action": action, "object_type": object_type, "object_id": object_id, "study_id": study_id,
                   "outcome": outcome, "remote": remote,
                   "detail": json.dumps(detail, sort_keys=True, ensure_ascii=False) if detail else None}
            h = _digest(prev, rec)
            c.execute("INSERT INTO audit(seq,ts,actor_id,actor_name,role,action,object_type,object_id,study_id,outcome,"
                      "remote,detail,prev_hash,hash) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (seq, ts, rec["actor_id"], rec["actor_name"], rec["role"], action, rec["object_type"],
                       rec["object_id"], study_id, outcome, remote, rec["detail"], prev, h))
        return seq

    def records(self, study_id: Optional[str] = None, limit: int = 1000) -> list[dict]:
        if study_id:
            rows = self.db.all("SELECT * FROM audit WHERE study_id=? ORDER BY seq LIMIT ?", (study_id, limit))
        else:
            rows = self.db.all("SELECT * FROM audit ORDER BY seq LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def verify(self, expect_seq: Optional[int] = None, expect_hash: Optional[str] = None) -> dict:
        """Walk the chain. Returns {"ok": bool, "records": n, "head_seq", "head_hash", "problems": [...]}."""
        problems: list[str] = []
        prev, expected_seq, n = GENESIS, 1, 0
        head_seq, head_hash = 0, GENESIS
        cur = self.db.conn().execute("SELECT * FROM audit ORDER BY seq")
        for r in cur:
            n += 1
            if r["seq"] != expected_seq:
                problems.append(f"gap before seq {r['seq']}: expected {expected_seq} (record(s) deleted or inserted)")
                expected_seq = r["seq"]
            if r["prev_hash"] != prev:
                problems.append(f"seq {r['seq']}: prev_hash does not match the preceding record (chain broken)")
            rec = {k: r[k] for k in _FIELDS}
            if _digest(r["prev_hash"], rec) != r["hash"]:
                problems.append(f"seq {r['seq']}: record content does not match its hash (edited)")
            prev, expected_seq = r["hash"], r["seq"] + 1
            head_seq, head_hash = r["seq"], r["hash"]
        if expect_seq is not None and head_seq != expect_seq:
            problems.append(f"head seq is {head_seq}, expected {expect_seq} (tail truncated or extended)")
        if expect_hash is not None and head_hash != expect_hash:
            problems.append("head hash differs from the expected anchor")
        return {"ok": not problems, "records": n, "head_seq": head_seq, "head_hash": head_hash, "problems": problems}
