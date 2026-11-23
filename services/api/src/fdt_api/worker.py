"""Worker process: ``python -m fdt_api.worker --kinds simulation|ingestion[,..]``.

A *slot* process claims one job at a time from the SQLite queue, runs it in a **separate spawned OS process**
(heavy imports, BLAS threads capped), renews the lease every ``FDT_HEARTBEAT_S``, enforces cancellation and the
per-kind timeout by terminating the job process, cleans partial outputs and scratch, and records the outcome.
The API process launches slots itself (``FDT_EMBED_WORKERS=1``, default), but they can also run standalone on
another machine that shares ``FDT_DATA_DIR`` (or ``FDT_DB_PATH``) and the key: ``FDT_EMBED_WORKERS=0`` on the API.
"""
from __future__ import annotations

import argparse
import importlib
import json
import logging
import multiprocessing as mp
import os
import shutil
import signal
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from .cleanup import cleanup_job_outputs
from .config import Settings
from .jobs import JobCancelled, JobContext, JobError, JobQueue, dump_exception_site, supervisor_alive, windows_process_exited
from .store import Store

log = logging.getLogger("fdt_api.worker")
DEFAULT_ENTRIES = {"ingestion": "fdt_api.pipelines:job_ingestion", "simulation": "fdt_api.pipelines:job_simulation",
                   "registration": "fdt_api.registration:job_registration"}


def _cap_blas_threads(n: int) -> None:
    for v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS",
              "VECLIB_MAXIMUM_THREADS", "BLIS_NUM_THREADS"):
        os.environ[v] = str(n)


def _set_pdeathsig() -> None:
    try:  # Linux: die with the supervising slot process (SIGKILL of the slot must not leave an orphan solver running)
        import ctypes
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
    except Exception:
        pass


def resolve_entry(job: dict, settings: Settings):
    entry = job.get("entry") or DEFAULT_ENTRIES[job["kind"]]
    if job.get("entry") and not (settings.allow_test_jobs and entry.startswith("fdt_api.testing_jobs:")):
        raise JobError("custom job entry points are disabled")
    mod, fn = entry.split(":")
    return getattr(importlib.import_module(mod), fn)


def _watch_windows_slot(slot_pid: int) -> None:
    if windows_process_exited(slot_pid, 0xFFFFFFFF):  # INFINITE
        os._exit(75)


# ====================================================================================== job process
def child_main(job_id: str, worker_id: str, scratch: str, slot_pid: int) -> None:
    _set_pdeathsig()
    if not supervisor_alive(slot_pid):  # the slot died before PDEATHSIG was armed (race): do not run as an orphan
        os._exit(75)
    if os.name == "nt":
        threading.Thread(target=_watch_windows_slot, args=(slot_pid,), daemon=True, name="fdt-slot-watch").start()
    settings = Settings()
    store = Store(settings)
    queue = JobQueue(store.db, settings)
    job = queue.get(job_id)
    ctx = JobContext(queue, store, job, worker_id, Path(scratch), slot_pid)
    ctx.log(f"job process started pid={os.getpid()} attempt {job['attempts']}/{job['max_attempts']} "
            f"BLAS threads={os.environ.get('OMP_NUM_THREADS')}")
    status, result, error = "failed", None, None
    try:
        fn = resolve_entry(job, settings)
        result = fn(ctx, store, settings, job["params"]) or {}
        status = "succeeded"
    except JobCancelled:
        status = "cancelled"
        ctx.log("cancelled by request; cleaning partial outputs")
        cleanup_job_outputs(store, job)
    except JobError as e:
        error = str(e)
        ctx.log(f"job failed: {e}", "ERROR")
    except BaseException as e:  # noqa: BLE001 - readable message to the user, frames only in the server log
        error = f"{type(e).__name__}: {e}"[:600]
        log.error("job %s crashed: %s at %s", job_id, type(e).__name__, dump_exception_site(e))
        ctx.log(f"job crashed: {type(e).__name__} at {dump_exception_site(e)}", "ERROR")
    ctx.log(f"job process finished: {status}")
    ctx.flush_log()
    shutil.rmtree(scratch, ignore_errors=True)  # plaintext is gone BEFORE the job is reported finished (slot sweeps again)
    queue.finish(job_id, worker_id, status, result, error)


# ====================================================================================== slot process
class Slot:
    def __init__(self, settings: Settings, kinds: tuple[str, ...], slot: str, parent_pid: Optional[int],
                 stop_file: Optional[Path] = None):
        self.st, self.kinds, self.slot, self.parent_pid = settings, kinds, slot, parent_pid
        self.worker_id = f"{socket.gethostname()}:{os.getpid()}:{slot}"
        self.store = Store(settings)
        self.queue = JobQueue(self.store.db, settings)
        self.stopping = False
        self.stop_file = stop_file
        _cap_blas_threads(settings.blas_threads())
        signal.signal(signal.SIGTERM, self._on_term)
        signal.signal(signal.SIGINT, self._on_term)
        self.store.sweep_scratch()

    def _on_term(self, *_a) -> None:
        self.stopping = True

    def parent_alive(self) -> bool:
        if self.parent_pid is None:
            return True
        return supervisor_alive(self.parent_pid)  # POSIX: re-parented (to init/subreaper) once the API process is gone

    def should_stop(self) -> bool:
        return self.stopping or (self.stop_file is not None and self.stop_file.exists()) or not self.parent_alive()

    def run(self) -> None:
        last_reap = 0.0
        log.info("worker %s up, kinds=%s", self.worker_id, ",".join(self.kinds))
        while not self.should_stop():
            if time.time() - last_reap > 1.0:
                last_reap = time.time()
                try:
                    if self.queue.reap_expired():
                        self.store.sweep_scratch()
                except Exception:
                    log.exception("reap failed")
            try:
                job = self.queue.claim(self.worker_id, self.kinds, os.getpid())
            except Exception:
                log.exception("claim failed")
                job = None
            if job is None:
                time.sleep(0.2)
                continue
            self.run_job(job)
        log.info("worker %s exiting", self.worker_id)

    def run_job(self, job: dict) -> None:
        jid = job["job_id"]
        scratch = self.store.new_scratch(f"job-{jid}")
        from .jobs import JobLogger
        jl = JobLogger(self.store, jid, job["study_id"])
        jl.write(f"claimed by {self.worker_id}")
        proc = mp.get_context("spawn").Process(target=child_main, args=(jid, self.worker_id, str(scratch), os.getpid()), name=f"fdt-job-{jid[:8]}")
        proc.start()
        self.queue.set_pid(jid, proc.pid)
        t0 = time.time()
        timeout = float(job.get("timeout_s") or self.st.timeout_for(job["kind"]))
        outcome: Optional[tuple[str, str]] = None  # (status, error)
        while proc.is_alive():
            time.sleep(min(0.25, self.st.heartbeat_s))
            owned, cancel = self.queue.heartbeat(jid, self.worker_id)
            if not owned:
                outcome = ("lost", "job was taken away from this worker")
                self._kill(proc)
                break
            if cancel:
                jl.write("cancel requested: terminating the job process")
                self._kill(proc)
                outcome = ("cancelled", "")
                break
            if time.time() - t0 > timeout:
                jl.write(f"timeout after {timeout:g} s: terminating the job process", "ERROR")
                self._kill(proc)
                outcome = ("failed", f"timeout: the job exceeded its limit of {timeout:g} s and was terminated")
                break
            if self.should_stop():
                jl.write("worker shutting down: terminating the job process and re-queueing the job")
                self._kill(proc)
                outcome = ("released", "")
                break
        proc.join(5)
        shutil.rmtree(scratch, ignore_errors=True)
        try:
            if outcome is None:
                row = self.queue.get(jid)
                if row and row["status"] == "running":  # process ended without recording an outcome
                    code = proc.exitcode
                    why = f"signal {signal.Signals(-code).name}" if code is not None and code < 0 else f"exit code {code}"
                    jl.write(f"job process died unexpectedly ({why})", "ERROR")
                    if self.queue.requeue_after_crash(jid, self.worker_id, f"job process died: {why}"):
                        jl.write("idempotent job re-queued for another attempt")
                    else:
                        self.queue.finish(jid, self.worker_id, "failed", None, f"job process died unexpectedly ({why})")
            elif outcome[0] == "cancelled":
                cleanup_job_outputs(self.store, job)
                self.queue.finish(jid, self.worker_id, "cancelled")
            elif outcome[0] == "failed":
                self.queue.finish(jid, self.worker_id, "failed", None, outcome[1])
            elif outcome[0] == "released":
                if not self.queue.release(jid, self.worker_id):
                    self.queue.finish(jid, self.worker_id, "cancelled")
        finally:
            jl.flush()
            shutil.rmtree(scratch, ignore_errors=True)

    @staticmethod
    def _kill(proc) -> None:
        if proc.is_alive():
            proc.terminate()
            proc.join(3)
        if proc.is_alive():
            proc.kill()
            proc.join(3)


def main(argv: Optional[list[str]] = None) -> int:
    from .logging_setup import configure_logging
    configure_logging()
    ap = argparse.ArgumentParser(description="FDT worker slot")
    ap.add_argument("--kinds", default="simulation,ingestion")
    ap.add_argument("--slot", default="0")
    ap.add_argument("--parent-pid", type=int, default=None)
    ap.add_argument("--stop-file", type=Path, default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    settings = Settings()
    try:
        settings.check()
    except Exception as e:
        print(e, file=sys.stderr)
        return 2
    Slot(settings, tuple(a.kinds.split(",")), a.slot, a.parent_pid, a.stop_file).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
