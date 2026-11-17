"""SQLite metadata database: WAL, foreign keys, ``secure_delete``, versioned idempotent migrations.

One connection per thread (``threading.local``) and per process; writes use ``BEGIN IMMEDIATE`` so concurrent
processes (API + workers) serialise cleanly under WAL with a long busy timeout. The DB holds NO study content:
users, sessions, a study index, the job queue and the audit chain. Manifests/artifacts are encrypted files.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "initial schema", """
    CREATE TABLE IF NOT EXISTS users(
      id TEXT PRIMARY KEY,
      username TEXT NOT NULL UNIQUE COLLATE NOCASE,
      password_hash TEXT NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('admin','clinician','viewer')),
      disabled INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL,
      password_changed_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS sessions(
      id TEXT PRIMARY KEY,
      token_hash TEXT NOT NULL UNIQUE,
      user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      created_at REAL NOT NULL,
      last_seen REAL NOT NULL,
      idle_expires REAL NOT NULL,
      abs_expires REAL NOT NULL,
      revoked INTEGER NOT NULL DEFAULT 0,
      remote TEXT
    );
    CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
    CREATE TABLE IF NOT EXISTS login_attempts(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      key TEXT NOT NULL,
      ts REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS login_attempts_key ON login_attempts(key, ts);
    CREATE TABLE IF NOT EXISTS studies(
      study_id TEXT PRIMARY KEY,
      owner_id TEXT NOT NULL REFERENCES users(id),
      created_at TEXT NOT NULL,
      status TEXT NOT NULL CHECK(status IN ('uploading','processing','ready','failed','deleting','deleted')),
      retain_until TEXT,
      encrypted INTEGER NOT NULL DEFAULT 1,
      wrapped_key BLOB,
      master_kid TEXT,
      key_id TEXT,
      ingestion_job_id TEXT,
      n_sources INTEGER NOT NULL DEFAULT 0,
      n_layers INTEGER NOT NULL DEFAULT 0,
      deleted_at TEXT
    );
    CREATE INDEX IF NOT EXISTS studies_owner ON studies(owner_id);
    CREATE TABLE IF NOT EXISTS study_shares(
      study_id TEXT NOT NULL REFERENCES studies(study_id) ON DELETE CASCADE,
      user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      permission TEXT NOT NULL CHECK(permission IN ('read','write')),
      granted_by TEXT,
      created_at TEXT NOT NULL,
      PRIMARY KEY(study_id, user_id)
    );
    CREATE TABLE IF NOT EXISTS jobs(
      job_id TEXT PRIMARY KEY,
      kind TEXT NOT NULL,
      entry TEXT,
      status TEXT NOT NULL CHECK(status IN ('queued','running','succeeded','failed','cancelled')),
      progress REAL NOT NULL DEFAULT 0,
      stage TEXT NOT NULL DEFAULT 'queued',
      error TEXT,
      result_json TEXT,
      params_json TEXT NOT NULL DEFAULT '{}',
      study_id TEXT,
      owner_id TEXT,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      started_at TEXT,
      finished_at TEXT,
      worker_id TEXT,
      worker_pid INTEGER,
      pid INTEGER,
      lease_expires REAL,
      attempts INTEGER NOT NULL DEFAULT 0,
      max_attempts INTEGER NOT NULL DEFAULT 1,
      cancel_requested INTEGER NOT NULL DEFAULT 0,
      timeout_s REAL
    );
    CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status, kind);
    CREATE INDEX IF NOT EXISTS jobs_study ON jobs(study_id);
    CREATE TABLE IF NOT EXISTS audit(
      seq INTEGER PRIMARY KEY AUTOINCREMENT,
      ts TEXT NOT NULL,
      actor_id TEXT,
      actor_name TEXT,
      role TEXT,
      action TEXT NOT NULL,
      object_type TEXT,
      object_id TEXT,
      study_id TEXT,
      outcome TEXT NOT NULL,
      remote TEXT,
      detail TEXT,
      prev_hash TEXT NOT NULL,
      hash TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS audit_study ON audit(study_id);
    """),
    (3, "derived studies: parent link + staged (unpublished) state", """
    ALTER TABLE studies ADD COLUMN parent_study_id TEXT;
    ALTER TABLE studies ADD COLUMN published INTEGER NOT NULL DEFAULT 1;
    CREATE INDEX IF NOT EXISTS studies_parent ON studies(parent_study_id);
    """),
    (2, "job and study indexes for sweeps", """
    CREATE INDEX IF NOT EXISTS studies_retain ON studies(retain_until);
    CREATE INDEX IF NOT EXISTS jobs_lease ON jobs(status, lease_expires);
    """),
]


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._pid = os.getpid()
        self.migrate()
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    # ------------------------------------------------------------------ connections
    def conn(self) -> sqlite3.Connection:
        if getattr(self._local, "pid", None) != os.getpid():  # forked: never share a connection
            self._local = threading.local()
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(str(self.path), timeout=60.0, isolation_level=None, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA secure_delete=ON")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA busy_timeout=60000")
            self._local.c = c
            self._local.pid = os.getpid()
        return c

    def close(self) -> None:
        c = getattr(self._local, "c", None)
        if c is not None:
            try:
                c.close()
            finally:
                self._local.c = None

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """Write transaction (``BEGIN IMMEDIATE``): commit on success, roll back on any exception."""
        c = self.conn()
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
        except BaseException:
            c.execute("ROLLBACK")
            raise
        else:
            c.execute("COMMIT")

    def one(self, sql: str, args: tuple = ()) -> Optional[sqlite3.Row]:
        return self.conn().execute(sql, args).fetchone()

    def all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        return self.conn().execute(sql, args).fetchall()

    def run(self, sql: str, args: tuple = ()) -> int:
        return self.conn().execute(sql, args).rowcount

    def checkpoint_truncate(self) -> None:
        try:
            self.conn().execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass

    # ------------------------------------------------------------------ migrations
    def migrate(self) -> list[int]:
        """Apply pending migrations (idempotent: safe to call from several processes at once)."""
        c = self.conn()
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, name TEXT NOT NULL, "
                  "applied_at TEXT NOT NULL)")
        applied: list[int] = []
        for version, name, sql in sorted(MIGRATIONS):
            c.execute("BEGIN IMMEDIATE")
            try:
                if c.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone():
                    c.execute("ROLLBACK")
                    continue
                for stmt in [s.strip() for s in sql.split(";") if s.strip()]:
                    c.execute(stmt)
                c.execute("INSERT INTO schema_migrations(version,name,applied_at) VALUES(?,?,datetime('now'))",
                          (version, name))
                c.execute("COMMIT")
                applied.append(version)
            except BaseException:
                c.execute("ROLLBACK")
                raise
        return applied

    def schema_version(self) -> int:
        r = self.one("SELECT MAX(version) v FROM schema_migrations")
        return int(r["v"] or 0)


def row_to_dict(r: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
    return dict(r) if r is not None else None
