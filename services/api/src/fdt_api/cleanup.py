"""Removal of partial outputs of a cancelled job (light module: imported by the worker slot without numpy/ITK)."""
from __future__ import annotations

import logging
import uuid

from .store import Store

log = logging.getLogger("fdt_api.cleanup")


def cleanup_job_outputs(store: Store, job: dict) -> None:
    """Called after a running job was terminated on request. Never raises."""
    sid = job.get("study_id")
    try:
        if job["kind"] == "registration":
            child = (job.get("params") or {}).get("child_id")
            row = store.study_row(child) if child else None
            if row is not None and not row["published"]:
                from .audit import Actor
                store.erase_study(child, Actor.system("job-cleanup"), reason="registration_cancelled", wait_jobs_s=0)
            return
        if not sid or not store.exists(sid):
            return
        if job["kind"] == "simulation":
            sim = (job.get("params") or {}).get("simulation_id")
            if sim:
                rel = store.sim_rel(sim)
                store.remove_tree(sid, rel + ".partial")
                store.remove_tree(sid, rel + ".ckpt")
                m = store.read_manifest(sid)
                if m is not None and all(s.simulation_id != str(uuid.UUID(sim)) for s in m.simulations):
                    store.remove_tree(sid, rel)  # published directory that never made it into the manifest
        elif job["kind"] == "ingestion":
            for d in ("layers", "labels"):
                store.remove_tree(sid, d)
            store.remove_file(sid, "manifest.json")
    except Exception:  # pragma: no cover - cleanup must not mask the cancellation
        log.exception("cleanup after cancel failed for job %s", job.get("job_id"))
