"""Durable job queue in SQLite + job log + the worker supervisor used by the API process.

Lifecycle (see docs/modules/platform.md)::

    queued --claim--> running --child ok--> succeeded
       |                 |  \\--job error / exception / timeout--> failed
       |                 |  \\--cancel (process terminated, partial outputs cleaned)--> cancelled
       |                 \\--lease expired (worker lost): attempts < max -> queued (idempotent kinds) | else failed
       \\--cancel--> cancelled          failed --retry--> queued (checkpoints are reused)

Claiming is one ``BEGIN IMMEDIATE`` transaction (SELECT oldest queued + UPDATE), so two workers can never claim the
same job. A running job holds a *lease* renewed by its worker's heartbeat; anyone (API supervisor or any worker) may
run ``reap_expired()``.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .config import Settings
from .db import Database
from .store import Store, new_id, now_iso


def windows_process_exited(pid: int, timeout_ms: int = 0) -> bool:
    """Wait on the process handle itself, which stays valid even if the PID is reused."""
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # ERROR_INVALID_PARAMETER, the PID is gone
            return True
        raise ctypes.WinError(error)
    try:
        result = kernel.WaitForSingleObject(handle, timeout_ms)
        if result == 0:  # WAIT_OBJECT_0
            return True
        if result == 258:  # WAIT_TIMEOUT
            return False
        raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(handle)


def supervisor_alive(pid: int) -> bool:
    """On Windows the venv launcher can be the direct parent of the slot."""
    return not windows_process_exited(pid) if os.name == "nt" else os.getppid() == pid


log = logging.getLogger("fdt_api.jobs")
TERMINAL = ("succeeded", "failed", "cancelled")
IDEMPOTENT_KINDS = ("ingestion",)


class JobCancelled(Exception):
    pass


class JobError(Exception):
    """A failure whose message is meant to be shown to the user as-is."""


def _decode(r) -> Optional[dict]:
    if r is None:
        return None
    d = dict(r)
    d["params"] = json.loads(d.pop("params_json") or "{}")
    d["result"] = json.loads(d.pop("result_json")) if d.get("result_json") else None
    d.pop("result_json", None)
    return d


class JobQueue:
    def __init__(self, db: Database, settings: Settings):
        self.db, self.st = db, settings

    # ------------------------------------------------------------------ submit / read
    def submit(self, kind: str, *, study_id: Optional[str] = None, owner_id: Optional[str] = None,
               params: Optional[dict] = None, job_id: Optional[str] = None, entry: Optional[str] = None,
               max_attempts: Optional[int] = None, timeout_s: Optional[float] = None) -> str:
        job_id = job_id or new_id()
        if entry is not None and not (self.st.allow_test_jobs and entry.startswith("fdt_api.testing_jobs:")):
            raise ValueError("custom job entry points are only allowed with FDT_ALLOW_TEST_JOBS=1 (testing only)")
        if max_attempts is None:
            max_attempts = self.st.ingest_max_attempts if kind in IDEMPOTENT_KINDS else 1
        self.db.run("INSERT INTO jobs(job_id,kind,entry,status,stage,params_json,study_id,owner_id,created_at,updated_at,"
                    "max_attempts,timeout_s) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (job_id, kind, entry, "queued", "queued", json.dumps(params or {}), study_id, owner_id, now_iso(),
                     now_iso(), max_attempts, timeout_s or self.st.timeout_for(kind)))
        return job_id

    def get(self, job_id: str) -> Optional[dict]:
        return _decode(self.db.one("SELECT * FROM jobs WHERE job_id=?", (job_id,)))

    def queue_position(self, job_id: str) -> Optional[int]:
        r = self.db.one("SELECT kind, rowid rid, status FROM jobs WHERE job_id=?", (job_id,))
        if r is None or r["status"] != "queued":
            return None
        n = self.db.one("SELECT COUNT(*) n FROM jobs WHERE status='queued' AND kind=? AND rowid<?", (r["kind"], r["rid"]))["n"]
        return int(n) + 1

    def public(self, job_id: str) -> Optional[dict]:
        j = self.get(job_id)
        if j is None:
            return None
        out = {k: j[k] for k in ("job_id", "kind", "status", "progress", "stage", "error", "result")}
        # additive, only when meaningful, so the documented shape of a settled job is unchanged
        pos = self.queue_position(job_id)
        if pos is not None:
            out["queue_position"] = pos
        if j["attempts"] > 1:
            out["attempts"] = j["attempts"]
            out["max_attempts"] = j["max_attempts"]
        if j["cancel_requested"] and j["status"] == "running":
            out["cancel_requested"] = True
        return out

    def jobs_of_study(self, study_id: str) -> list[dict]:
        return [_decode(r) for r in self.db.all("SELECT * FROM jobs WHERE study_id=?", (study_id,))]  # type: ignore[misc]

    def wait(self, job_id: str, timeout: float = 60.0) -> dict:
        t0 = time.time()
        while time.time() - t0 < timeout:
            j = self.get(job_id)
            if j and j["status"] in TERMINAL:
                return j
            time.sleep(0.05)
        raise TimeoutError(job_id)

    def counts(self) -> dict:
        return {r["status"]: r["n"] for r in self.db.all("SELECT status, COUNT(*) n FROM jobs GROUP BY status")}

    # ------------------------------------------------------------------ worker side
    def claim(self, worker_id: str, kinds: tuple[str, ...], worker_pid: int) -> Optional[dict]:
        q = ",".join("?" * len(kinds))
        now = time.time()
        with self.db.tx() as c:
            r = c.execute(f"SELECT job_id FROM jobs WHERE status='queued' AND cancel_requested=0 AND kind IN ({q}) "
                          "ORDER BY rowid LIMIT 1", kinds).fetchone()
            if r is None:
                return None
            c.execute("UPDATE jobs SET status='running', worker_id=?, worker_pid=?, pid=NULL, attempts=attempts+1, "
                      "lease_expires=?, stage='starting', started_at=COALESCE(started_at, ?), updated_at=?, error=NULL "
                      "WHERE job_id=? AND status='queued'", (worker_id, worker_pid, now + self.st.lease_s, now_iso(), now_iso(), r["job_id"]))
        return self.get(r["job_id"])

    def set_pid(self, job_id: str, pid: int) -> None:
        self.db.run("UPDATE jobs SET pid=? WHERE job_id=?", (pid, job_id))

    def heartbeat(self, job_id: str, worker_id: str) -> tuple[bool, bool]:
        """Renew the lease. Returns (still_owned, cancel_requested)."""
        n = self.db.run("UPDATE jobs SET lease_expires=? WHERE job_id=? AND worker_id=? AND status='running'",
                        (time.time() + self.st.lease_s, job_id, worker_id))
        if n == 0:
            return False, False
        r = self.db.one("SELECT cancel_requested FROM jobs WHERE job_id=?", (job_id,))
        return True, bool(r["cancel_requested"])

    def cancel_flag(self, job_id: str) -> bool:
        r = self.db.one("SELECT cancel_requested, status FROM jobs WHERE job_id=?", (job_id,))
        return r is None or bool(r["cancel_requested"]) or r["status"] in ("cancelled",)

    def update(self, job_id: str, stage: Optional[str] = None, progress: Optional[float] = None) -> None:
        sets, args = ["updated_at=?"], [now_iso()]
        if stage is not None:
            sets.append("stage=?")
            args.append(stage)
        if progress is not None:
            sets.append("progress=?")
            args.append(float(min(1.0, max(0.0, progress))))
        self.db.run(f"UPDATE jobs SET {', '.join(sets)} WHERE job_id=? AND status='running'", (*args, job_id))

    def finish(self, job_id: str, worker_id: Optional[str], status: str, result: Optional[dict] = None,
               error: Optional[str] = None) -> bool:
        assert status in TERMINAL
        stage = {"succeeded": "done", "failed": "failed", "cancelled": "cancelled"}[status]
        with self.db.tx() as c:
            cond, args = ("job_id=? AND status='running'", [job_id])
            if worker_id is not None:
                cond += " AND worker_id=?"
                args.append(worker_id)
            r = c.execute(f"SELECT study_id, kind FROM jobs WHERE {cond}", args).fetchone()
            if r is None:
                return False
            c.execute(f"UPDATE jobs SET status=?, stage=?, error=?, result_json=?, finished_at=?, updated_at=?, lease_expires=NULL, "
                      f"pid=NULL, progress=CASE WHEN ?='succeeded' THEN 1.0 ELSE progress END WHERE {cond}",
                      (status, stage, (error or None) and error[:600], json.dumps(result) if result is not None else None,
                       now_iso(), now_iso(), status, *args))
            if status != "succeeded" and r["kind"] == "ingestion" and r["study_id"]:
                c.execute("UPDATE studies SET status='failed' WHERE study_id=? AND status IN ('processing','uploading')", (r["study_id"],))
        return True

    def release(self, job_id: str, worker_id: str) -> bool:
        """Graceful shutdown: put a running job back in the queue (the attempt is not counted)."""
        return self.db.run("UPDATE jobs SET status='queued', stage='queued (worker shut down)', worker_id=NULL, pid=NULL, "
                           "lease_expires=NULL, attempts=MAX(0, attempts-1), updated_at=? WHERE job_id=? AND worker_id=? "
                           "AND status='running' AND cancel_requested=0", (now_iso(), job_id, worker_id)) > 0

    def requeue_after_crash(self, job_id: str, worker_id: str, why: str) -> bool:
        """The job process died but the worker lives: idempotent kinds with attempts left go back to the queue."""
        return self.db.run("UPDATE jobs SET status='queued', stage=?, progress=0, worker_id=NULL, pid=NULL, lease_expires=NULL, "
                           "updated_at=? WHERE job_id=? AND worker_id=? AND status='running' AND kind IN ('ingestion') "
                           "AND attempts<max_attempts AND cancel_requested=0",
                           (f"queued (re-queued: {why})"[:200], now_iso(), job_id, worker_id)) > 0

    # ------------------------------------------------------------------ user actions
    def cancel(self, job_id: str) -> Optional[dict]:
        with self.db.tx() as c:
            r = c.execute("SELECT status, stage FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if r is None:
                return None
            if r["status"] == "queued":
                c.execute("UPDATE jobs SET status='cancelled', stage='cancelled', cancel_requested=1, finished_at=?, updated_at=? "
                          "WHERE job_id=?", (now_iso(), now_iso(), job_id))
            elif r["status"] == "running":
                c.execute("UPDATE jobs SET cancel_requested=1, stage=?, updated_at=? WHERE job_id=?",
                          (f"cancelling ({r['stage']})"[:200] if not r["stage"].startswith("cancelling") else r["stage"], now_iso(), job_id))
        return self.get(job_id)

    def retry(self, job_id: str) -> bool:
        """failed -> queued again (same job id, same params; simulation checkpoints are reused)."""
        return self.db.run("UPDATE jobs SET status='queued', stage='queued (retry)', progress=0, error=NULL, result_json=NULL, "
                           "finished_at=NULL, cancel_requested=0, attempts=0, worker_id=NULL, pid=NULL, lease_expires=NULL, "
                           "updated_at=? WHERE job_id=? AND status='failed'", (now_iso(), job_id)) > 0

    def reap_expired(self) -> list[tuple[str, str]]:
        """Handle running jobs whose lease expired (worker killed/crashed/hung). Returns [(job_id, new_status)]."""
        now = time.time()
        out: list[tuple[str, str]] = []
        with self.db.tx() as c:
            rows = c.execute("SELECT job_id, attempts, max_attempts, cancel_requested, kind, study_id FROM jobs "
                             "WHERE status='running' AND lease_expires IS NOT NULL AND lease_expires<?", (now,)).fetchall()
            for r in rows:
                jid = r["job_id"]
                if r["cancel_requested"]:
                    c.execute("UPDATE jobs SET status='cancelled', stage='cancelled', finished_at=?, updated_at=?, lease_expires=NULL, pid=NULL "
                              "WHERE job_id=?", (now_iso(), now_iso(), jid))
                    out.append((jid, "cancelled"))
                elif r["kind"] in IDEMPOTENT_KINDS and r["attempts"] < r["max_attempts"]:
                    c.execute("UPDATE jobs SET status='queued', stage=?, progress=0, worker_id=NULL, pid=NULL, lease_expires=NULL, "
                              "updated_at=? WHERE job_id=?",
                              (f"queued (re-queued after worker loss, attempt {r['attempts']}/{r['max_attempts']} used)", now_iso(), jid))
                    out.append((jid, "queued"))
                else:
                    c.execute("UPDATE jobs SET status='failed', stage='failed', error=?, finished_at=?, updated_at=?, lease_expires=NULL, pid=NULL "
                              "WHERE job_id=?",
                              (f"worker lost: no heartbeat for {self.st.lease_s:g} s (process crashed or was killed); "
                               f"attempt {r['attempts']}/{r['max_attempts']}", now_iso(), now_iso(), jid))
                    if r["kind"] == "ingestion" and r["study_id"]:
                        c.execute("UPDATE studies SET status='failed' WHERE study_id=? AND status IN ('processing','uploading')", (r["study_id"],))
                    out.append((jid, "failed"))
        for jid, st in out:
            log.warning("job %s reaped after lease expiry -> %s", jid, st)
        return out


# ====================================================================================== job log
class JobLogger:
    """Per-job log: lines buffered then written as small independent encrypted segments
    ``logs/<job_id>/<ns>-<pid>-<n>.log`` (append-only without rewriting AEAD streams). Jobs that belong to no study
    (diagnostic jobs) log in plaintext under ``<data>/joblogs``."""

    MAX_LINES = 5000

    def __init__(self, store: Store, job_id: str, study_id: Optional[str]):
        self.store, self.job_id, self.study_id = store, job_id, study_id
        self._buf: list[str] = []
        self._n = 0
        self._lines = 0
        self._last = 0.0

    def write(self, msg: str, level: str = "INFO") -> None:
        if self._lines >= self.MAX_LINES:
            return
        self._lines += 1
        self._buf.append(f"{datetime.now(timezone.utc).isoformat(timespec='milliseconds')} {level} {msg}")
        if time.time() - self._last > 0.5:
            self.flush()

    def flush(self) -> None:
        if not self._buf:
            return
        data = ("\n".join(self._buf) + "\n").encode("utf-8")
        self._buf.clear()
        self._last = time.time()
        name = f"{time.time_ns()}-{os.getpid()}-{self._n}.log"
        self._n += 1
        try:
            if self.study_id and self.store.exists(self.study_id):
                self.store.put_bytes(self.study_id, f"logs/{self.job_id}/{name}", data)
            elif not self.study_id:
                d = self.store.root / "joblogs" / self.job_id
                d.mkdir(parents=True, exist_ok=True, mode=0o700)
                (d / name).write_bytes(data)
        except Exception:  # logging must never break a job
            log.exception("could not write job log segment")


def read_job_log(store: Store, job_id: str, study_id: Optional[str], tail: int = 200) -> str:
    chunks: list[str] = []
    if study_id:
        if store.study_row(study_id) is None or store.study_row(study_id)["status"] in ("deleted",):
            return ""
        for rel in store.list_files(study_id, f"logs/{job_id}"):
            chunks.append(store.read_bytes(study_id, rel).decode("utf-8", "replace"))
    else:
        d = store.root / "joblogs" / job_id
        if d.is_dir():
            chunks = [p.read_text("utf-8", "replace") for p in sorted(d.iterdir())]
    lines = "".join(chunks).splitlines()
    lines.sort(key=lambda s: s[:24])  # ISO timestamps sort chronologically across segments of different processes
    return "\n".join(lines[-max(1, tail):]) + ("\n" if lines else "")


class JobContext:
    """Handed to a job body running in its own OS process."""

    def __init__(self, queue: JobQueue, store: Store, job: dict, worker_id: str, scratch: Path, slot_pid: Optional[int] = None):
        self.queue, self.store, self.job, self.worker_id, self.scratch = queue, store, job, worker_id, scratch
        self.job_id = job["job_id"]
        self.params: dict = job["params"]
        self._logger = JobLogger(store, self.job_id, job["study_id"])
        self._last_cancel_check = 0.0
        self._ppid = slot_pid if slot_pid is not None else os.getppid()

    def update(self, stage: Optional[str] = None, progress: Optional[float] = None) -> None:
        self.queue.update(self.job_id, stage=stage, progress=progress)
        if stage:
            self.log(f"stage: {stage}" + (f" ({progress:.0%})" if progress is not None else ""))
        self._parent_alive()

    def log(self, msg: str, level: str = "INFO") -> None:
        self._logger.write(msg, level)

    def flush_log(self) -> None:
        self._logger.flush()

    def _parent_alive(self) -> None:
        if not supervisor_alive(self._ppid):  # the worker process that supervises us is gone
            os._exit(75)

    def check_cancel(self) -> None:
        self._parent_alive()
        now = time.time()
        if now - self._last_cancel_check > 0.2:
            self._last_cancel_check = now
            if self.queue.cancel_flag(self.job_id):
                raise JobCancelled()


def dump_exception_site(e: BaseException) -> str:
    """Stack frames only (no exception message, no locals): safe for a PHI-free server log."""
    return " <- ".join(f"{Path(f.filename).name}:{f.lineno}:{f.name}" for f in reversed(traceback.extract_tb(e.__traceback__)[-6:]))


# ====================================================================================== supervisor (API process)
class WorkerSupervisor:
    """Launches ``python -m fdt_api.worker`` slot processes and restarts them; also reaps expired leases."""

    def __init__(self, settings: Settings, store: Store, queue: JobQueue, spawn: bool = True):
        self.st, self.store, self.queue, self.spawn = settings, store, queue, spawn
        self.procs: dict[str, subprocess.Popen] = {}
        self._stop_files: dict[str, Path] = {}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._last_retention = 0.0

    def slots(self) -> dict[str, str]:
        d = {f"sim{i}": "simulation,registration" for i in range(self.st.workers)}
        d.update({f"ing{i}": "ingestion" for i in range(self.st.ingest_workers)})
        return d

    def _launch(self, slot: str, kind: str) -> None:
        env = {**os.environ, **self.st.to_env()}
        argv = [sys.executable, "-m", "fdt_api.worker", "--kinds", kind, "--slot", slot, "--parent-pid", str(os.getpid())]
        if os.name == "nt":
            # Multiprocessing's Windows spawn must inherit a non-blocking stdin.
            stop_file = self.store.scratch_root.resolve() / f"stop-{new_id()}"
            self._stop_files[slot] = stop_file
            argv.extend(("--stop-file", str(stop_file)))
        self.procs[slot] = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, close_fds=True)

    def ensure_started(self) -> None:
        with self._lock:
            if self._thread is None:
                if self.spawn:
                    for slot, kind in self.slots().items():
                        self._launch(slot, kind)
                self._thread = threading.Thread(target=self._loop, name="fdt-supervisor", daemon=True)
                self._thread.start()

    def _loop(self) -> None:
        last_sweep = 0.0
        while not self._stop.wait(0.5):
            try:
                if self.spawn:
                    for slot, kind in self.slots().items():
                        p = self.procs.get(slot)
                        if (p is None or p.poll() is not None) and not self._stop.is_set():
                            if p is not None:
                                log.error("worker slot %s exited with code %s; restarting", slot, p.returncode)
                                time.sleep(0.5)
                            if not self._stop.is_set():
                                self._launch(slot, kind)
                if self.queue.reap_expired():
                    self.store.sweep_scratch()  # plaintext scratch of a killed worker's job goes away right after the reap
                    self.store.sweep_unpublished()
                if time.time() - last_sweep > 30:
                    last_sweep = time.time()
                    self.store.sweep_scratch()
                    self.store.sweep_unpublished()
                if time.time() - self._last_retention > self.st.retention_sweep_s:  # per-study retain_until may be set via API
                    self._last_retention = time.time()
                    erased = self.store.sweep_retention()
                    if erased:
                        log.info("retention sweeper erased %d studies", len(erased))
            except Exception:
                log.exception("supervisor iteration failed")

    def alive(self) -> dict[str, bool]:
        return {s: (p.poll() is None) for s, p in self.procs.items()}

    def stop(self, timeout: float = 15.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2)
        for slot, p in self.procs.items():
            if p.poll() is not None:
                continue
            try:
                if slot in self._stop_files:
                    self._stop_files[slot].touch()
                else:
                    p.send_signal(signal.SIGTERM)
            except OSError:
                pass
        t0 = time.time()
        for p in self.procs.values():
            try:
                p.wait(max(0.1, timeout - (time.time() - t0)))
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self.procs.clear()
        for stop_file in self._stop_files.values():
            stop_file.unlink(missing_ok=True)
        self._stop_files.clear()
