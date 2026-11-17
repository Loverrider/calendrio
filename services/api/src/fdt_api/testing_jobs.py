"""Diagnostic job bodies used by the test-suite (enabled only with ``FDT_ALLOW_TEST_JOBS=1``). Not used in production."""
from __future__ import annotations

import os
import time
from pathlib import Path


def sleep(ctx, store, settings, params):
    """Run for ``seconds`` (checking for cancellation), report the process id, BLAS thread cap and scratch dir."""
    scratch_file = ctx.scratch / "plaintext-marker.txt"
    scratch_file.write_text("plaintext lives only in the private scratch dir")
    end = time.time() + float(params.get("seconds", 1))
    while time.time() < end:
        ctx.update(params.get("stage", "sleeping"), 0.5)
        ctx.check_cancel()
        time.sleep(0.05)
    return {"pid": os.getpid(), "omp": os.environ.get("OMP_NUM_THREADS"), "scratch": str(ctx.scratch),
            "scratch_mode": oct(Path(ctx.scratch).stat().st_mode & 0o777), "attempt": ctx.job["attempts"]}


def boom(ctx, store, settings, params):
    raise KeyError("secret internal detail")


def hang_uncooperative(ctx, store, settings, params):
    """Never checks for cancellation (like one long FEM solve): only killing the process can stop it."""
    ctx.update("solving (uncooperative)", 0.2)
    while True:
        time.sleep(0.05)


def crash_first_attempt(ctx, store, settings, params):
    """Killed (SIGKILL on itself) on attempt 1, succeeds afterwards: exercises re-queue of idempotent jobs."""
    if ctx.job["attempts"] < 2:
        ctx.update("about to crash", 0.1)
        ctx.flush_log()
        os.kill(os.getpid(), 9)
    return {"attempt": ctx.job["attempts"]}
