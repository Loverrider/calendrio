"""In-process job runner (ThreadPoolExecutor) with JSON-persisted job records.

HONEST SCOPE: this is a single-process runner, not a distributed queue. Jobs run in threads of the API process;
records are JSON files in ``<data>/jobs`` so they can be inspected after the fact. After a restart, jobs that
were queued/running are marked ``failed`` ("interrupted by restart"); they are NOT resumed. Cancellation is
cooperative: queued jobs cancel at once, running jobs stop at the next check between stages / ensemble samples
(a single FEM solve is not interruptible).
"""
from __future__ import annotations

import json
import logging
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Optional

from .store import new_id, now_iso, write_json_atomic

log = logging.getLogger("fdt_api.jobs")
TERMINAL = ("succeeded", "failed", "cancelled")


class JobCancelled(Exception):
    pass


class JobError(Exception):
    """A failure whose message is meant to be shown to the user as-is."""


class JobContext:
    def __init__(self, manager: "JobManager", job_id: str):
        self._m, self.job_id = manager, job_id

    def update(self, stage: Optional[str] = None, progress: Optional[float] = None) -> None:
        self._m._update(self.job_id, stage=stage, progress=progress)

    def check_cancel(self) -> None:
        if self._m.cancel_requested(self.job_id):
            raise JobCancelled()


class JobManager:
    def __init__(self, jobs_dir: Path, sim_workers: int = 1, ingest_workers: int = 2):
        self.dir = Path(jobs_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._jobs: dict[str, dict] = {}
        self._cancel: set[str] = set()
        self._pools = {
            "ingestion": ThreadPoolExecutor(max_workers=max(1, ingest_workers), thread_name_prefix="fdt-ingest"),
            "simulation": ThreadPoolExecutor(max_workers=max(1, sim_workers), thread_name_prefix="fdt-sim"),
        }
        self._recover()

    # ------------------------------------------------------------------ persistence
    def _path(self, job_id: str) -> Path:
        return self.dir / f"{job_id}.json"

    def _persist(self, rec: dict) -> None:
        write_json_atomic(self._path(rec["job_id"]), rec)

    def _recover(self) -> None:
        for p in self.dir.glob("*.json"):
            try:
                rec = json.loads(p.read_text())
            except Exception:
                continue
            if rec.get("status") in ("queued", "running"):
                rec.update(status="failed", error="interrupted by restart", stage="interrupted",
                           updated_at=now_iso())
                self._persist(rec)
            self._jobs[rec["job_id"]] = rec

    # ------------------------------------------------------------------ api
    def submit(self, kind: str, fn: Callable[[JobContext], Optional[dict]], study_id: Optional[str] = None,
               job_id: Optional[str] = None, pool: Optional[str] = None) -> str:
        job_id = job_id or new_id()
        rec = {"job_id": job_id, "kind": kind, "status": "queued", "progress": 0.0, "stage": "queued", "error": None,
               "result": None, "study_id": study_id, "created_at": now_iso(), "updated_at": now_iso()}
        with self._lock:
            self._jobs[job_id] = rec
            self._persist(rec)
        self._pools[pool or kind].submit(self._run, job_id, fn)
        return job_id

    def get(self, job_id: str) -> Optional[dict]:
        with self._lock:
            rec = self._jobs.get(job_id)
            return dict(rec) if rec else None

    def public(self, job_id: str) -> Optional[dict]:
        rec = self.get(job_id)
        if rec is None:
            return None
        return {k: rec[k] for k in ("job_id", "kind", "status", "progress", "stage", "error", "result")}

    def cancel_requested(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._cancel

    def cancel(self, job_id: str) -> Optional[dict]:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None:
                return None
            if rec["status"] == "queued":
                rec.update(status="cancelled", stage="cancelled", updated_at=now_iso())
                self._cancel.add(job_id)
                self._persist(rec)
            elif rec["status"] == "running":
                self._cancel.add(job_id)  # honoured at the next check
                rec.update(updated_at=now_iso())
                rec["stage"] = f"cancelling ({rec['stage']})"
                self._persist(rec)
            return dict(rec)

    def jobs_of_study(self, study_id: str) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._jobs.values() if r.get("study_id") == study_id]

    def wait(self, job_id: str, timeout: float = 60.0) -> dict:
        import time
        t0 = time.time()
        while time.time() - t0 < timeout:
            rec = self.get(job_id)
            if rec and rec["status"] in TERMINAL:
                return rec
            time.sleep(0.05)
        raise TimeoutError(job_id)

    def shutdown(self) -> None:
        for p in self._pools.values():
            p.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------------ internals
    def _update(self, job_id: str, stage: Optional[str] = None, progress: Optional[float] = None, **kw: Any) -> None:
        with self._lock:
            rec = self._jobs[job_id]
            if rec["status"] in TERMINAL:
                return
            if stage is not None:
                rec["stage"] = stage
            if progress is not None:
                rec["progress"] = float(min(1.0, max(0.0, progress)))
            rec.update(kw)
            rec["updated_at"] = now_iso()
            self._persist(rec)

    def _run(self, job_id: str, fn: Callable[[JobContext], Optional[dict]]) -> None:
        with self._lock:
            rec = self._jobs[job_id]
            if rec["status"] != "queued":  # cancelled while queued
                return
            rec.update(status="running", stage="starting", updated_at=now_iso())
            self._persist(rec)
        ctx = JobContext(self, job_id)
        try:
            ctx.check_cancel()
            result = fn(ctx)
            with self._lock:
                rec = self._jobs[job_id]
                rec.update(status="succeeded", progress=1.0, stage="done", result=result or {}, error=None,
                           updated_at=now_iso())
                self._persist(rec)
        except JobCancelled:
            with self._lock:
                self._jobs[job_id].update(status="cancelled", stage="cancelled", updated_at=now_iso())
                self._persist(self._jobs[job_id])
        except JobError as e:
            log.warning("job %s failed: %s", job_id, e)
            self._fail(job_id, str(e))
        except Exception as e:  # readable message to the client, full traceback only in the server log
            log.error("job %s crashed:\n%s", job_id, traceback.format_exc())
            self._fail(job_id, f"{type(e).__name__}: {e}"[:600])

    def _fail(self, job_id: str, msg: str) -> None:
        with self._lock:
            self._jobs[job_id].update(status="failed", error=msg, updated_at=now_iso())
            self._persist(self._jobs[job_id])
