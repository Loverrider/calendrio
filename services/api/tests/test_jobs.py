"""Process-based job system: claim atomicity, real cancellation, crash detection, restart, timeout, checkpoints, logs."""
import json
import os
import signal
import subprocess
import sys
import textwrap
import time

import pytest

from conftest import assert_private_paths, ingest, layer, make_client, run_sim, wait_job
from fdt_api.config import Settings
from fdt_api.db import Database
from fdt_api.jobs import JobQueue, windows_process_exited

API = "/api/v1"
HARD_KILL = getattr(signal, "SIGKILL", 9)  # Windows records the passed value as the process exit code.


def uid_of(c, name="clin"):
    return c.app.state.auth.user_by_name(name)["id"]


def submit(c, entry, kind="simulation", study_id=None, **kw):
    params = kw.pop("params", {})
    jid = c.app.state.jobs.submit(kind, study_id=study_id, owner_id=uid_of(c), params=params, entry=f"fdt_api.testing_jobs:{entry}", **kw)
    c.app.state.supervisor.ensure_started()
    return jid


def wait_for(pred, timeout=60.0, step=0.05):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = pred()
        if v:
            return v
        time.sleep(step)
    raise TimeoutError("condition not met")


def alive(pid):
    if os.name == "nt":
        return not windows_process_exited(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    if sys.platform != "linux":
        return True
    try:  # zombies count as gone
        with open(f"/proc/{pid}/stat") as proc_stat:
            return proc_stat.read().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


def running(c, jid):
    return wait_for(lambda: (lambda j: j if j["status"] == "running" and j["pid"] else None)(c.app.state.jobs.get(jid)), 60)


CLAIMER = textwrap.dedent("""
    import sys, time, os, json
    from fdt_api.config import Settings
    from fdt_api.db import Database
    from fdt_api.jobs import JobQueue
    db_path, name, out, go = sys.argv[1:5]
    st = Settings(data_dir=os.path.dirname(db_path), db_path=db_path, encryption="disabled")
    q = JobQueue(Database(db_path), st)
    while not os.path.exists(go):
        time.sleep(0.001)
    got = []
    while True:
        j = q.claim(name, ("simulation",), os.getpid())
        if j is None:
            break
        got.append(j["job_id"])
        q.finish(j["job_id"], name, "succeeded", {})
        time.sleep(0.004)
    json.dump(got, open(out, "w"))
""")


def test_claim_is_atomic_across_two_worker_processes(tmp_path):
    c = make_client(tmp_path, embed_workers=False)
    ids = [submit(c, "sleep", params={"seconds": 0}) for _ in range(60)]
    db_path = str(c.app.state.settings.database_path)
    go = tmp_path / "go"
    procs = []
    for i in (1, 2):
        procs.append(subprocess.Popen([sys.executable, "-c", CLAIMER, db_path, f"w{i}", str(tmp_path / f"out{i}.json"), str(go)]))
    time.sleep(1.5)  # both processes are up and spinning on the start flag
    go.write_text("x")
    for p in procs:
        assert p.wait(60) == 0
    a, b = (json.load(open(tmp_path / f"out{i}.json")) for i in (1, 2))
    assert sorted(a + b) == sorted(ids), "every job claimed exactly once"
    assert not (set(a) & set(b)) and len(a) > 0 and len(b) > 0
    assert all(c.app.state.jobs.get(j)["attempts"] == 1 and c.app.state.jobs.get(j)["status"] == "succeeded" for j in ids)


def test_queue_positions_and_fifo(tmp_path):
    c = make_client(tmp_path, embed_workers=False)
    a, b, d = (submit(c, "sleep", params={"seconds": 0}) for _ in range(3))
    assert [c.get(f"{API}/jobs/{j}").json()["queue_position"] for j in (a, b, d)] == [1, 2, 3]
    c.app.state.jobs.cancel(a)
    assert [c.get(f"{API}/jobs/{j}").json().get("queue_position") for j in (a, b, d)] == [None, 1, 2]


def test_cancel_running_simulation_terminates_the_process_and_publishes_nothing(tmp_path, phantom_files):
    c = make_client(tmp_path)
    sid, job = ingest(c, [phantom_files["nifti"]])
    assert job["status"] == "succeeded"
    r = run_sim(c, sid, ensemble_samples=20)
    assert r.status_code == 202
    jid, sim = r.json()["job_id"], r.json()["simulation_id"]
    j = wait_for(lambda: (lambda x: x if x["status"] == "running" and x["stage"].startswith(("solving", "ensemble")) and x["pid"] else None)(
        c.app.state.jobs.get(jid)), 120)
    pid = j["pid"]
    assert alive(pid)
    cj = c.post(f"{API}/jobs/{jid}/cancel").json()
    assert cj["status"] in ("running", "cancelled")
    assert wait_job(c, jid, timeout=60)["status"] == "cancelled"
    wait_for(lambda: not alive(pid), 10)  # the OS process is really gone
    assert not alive(pid)
    assert c.get(f"{API}/studies/{sid}/simulations/{sim}").status_code == 404
    m = c.get(f"{API}/studies/{sid}").json()
    assert m["simulations"] == []
    sim_files = [p for p in (tmp_path / "data" / "studies" / sid).rglob("*") if "simulations" in p.parts]
    assert sim_files == [], sim_files  # no deformed mesh, no summary, no checkpoints, no partial directory
    layer_id = layer(m, "skin")["id"]
    assert c.get(f"{API}/studies/{sid}/simulations/{sim}/layers/{layer_id}/mesh").status_code == 404
    assert list((tmp_path / "data" / "scratch").iterdir()) == []
    log = c.get(f"{API}/jobs/{jid}/log").text
    assert "cancel requested" in log
    # a new job still works after a cancel (slot survived)
    r2 = run_sim(c, sid, ensemble_samples=0)
    assert wait_job(c, r2.json()["job_id"])["status"] == "succeeded"


def test_uncooperative_job_is_killed_on_cancel(tmp_path):
    c = make_client(tmp_path)
    jid = submit(c, "hang_uncooperative")  # never calls check_cancel (like one long FEM solve)
    pid = running(c, jid)["pid"]
    assert c.post(f"{API}/jobs/{jid}/cancel").status_code == 200
    assert wait_job(c, jid, timeout=30)["status"] == "cancelled"
    wait_for(lambda: not alive(pid), 10)


def test_kill9_worker_process_mid_job_is_detected_and_reported(tmp_path):
    c = make_client(tmp_path, lease_s=2.0, heartbeat_s=0.3)
    jid = submit(c, "sleep", params={"seconds": 120})
    j = running(c, jid)
    os.kill(j["worker_pid"], HARD_KILL)  # the supervising worker slot dies without any cleanup
    wait_for(lambda: not alive(j["pid"]), 10)
    done = wait_job(c, jid, timeout=30)
    assert done["status"] == "failed" and "worker lost" in done["error"]
    # the API supervisor restarted the slot: new work still runs
    jid2 = submit(c, "sleep", params={"seconds": 0.2})
    assert wait_job(c, jid2, timeout=60)["status"] == "succeeded"
    wait_for(lambda: list((tmp_path / "data" / "scratch").iterdir()) == [], 20)  # leftover plaintext scratch is swept


def test_kill9_job_process_is_detected_by_its_worker(tmp_path):
    c = make_client(tmp_path)
    jid = submit(c, "sleep", params={"seconds": 120})
    j = running(c, jid)
    os.kill(j["pid"], HARD_KILL)
    done = wait_job(c, jid, timeout=30)
    reason = "exit code 9" if os.name == "nt" else "SIGKILL"
    assert done["status"] == "failed" and "died unexpectedly" in done["error"] and reason in done["error"]


def test_idempotent_ingestion_is_requeued_after_a_crash(tmp_path):
    c = make_client(tmp_path, ingest_max_attempts=3)
    jid = submit(c, "crash_first_attempt", kind="ingestion")  # attempt 1 kills itself with SIGKILL
    j = wait_job(c, jid, timeout=90)
    assert j["status"] == "succeeded" and j["result"]["attempt"] == 2
    log = c.get(f"{API}/jobs/{jid}/log?tail=100")  # study-less diagnostic job: the owner reads its (plaintext) log
    assert log.status_code == 200 and "died unexpectedly" in log.text and "re-queued for another attempt" in log.text


def test_idempotent_ingestion_is_requeued_after_worker_loss_but_simulation_is_not(tmp_path):
    c = make_client(tmp_path, lease_s=2.0, heartbeat_s=0.3, ingest_max_attempts=2)
    jid = submit(c, "sleep", kind="ingestion", params={"seconds": 6}, max_attempts=2)
    j = running(c, jid)
    os.kill(j["worker_pid"], HARD_KILL)
    done = wait_job(c, jid, timeout=60)
    assert done["status"] == "succeeded" and done["result"]["attempt"] == 2  # re-queued, second attempt ran on the new slot
    jid2 = submit(c, "sleep", kind="simulation", params={"seconds": 60})
    j2 = running(c, jid2)
    os.kill(j2["worker_pid"], HARD_KILL)
    assert wait_job(c, jid2, timeout=60)["status"] == "failed"


def test_queued_jobs_survive_an_api_restart_and_run_afterwards(tmp_path):
    c1 = make_client(tmp_path, embed_workers=False)
    ids = [submit(c1, "sleep", params={"seconds": 0.2}) for _ in range(3)]
    assert [c1.get(f"{API}/jobs/{j}").json()["status"] for j in ids] == ["queued"] * 3
    c1.app.state.close()  # "API restart": process state gone, DB + data dir remain
    c2 = make_client(tmp_path)  # same data dir, workers now enabled
    c2.app.state.supervisor.ensure_started()
    for j in ids:
        assert wait_job(c2, j, timeout=90)["status"] == "succeeded"


def test_graceful_shutdown_returns_running_job_to_the_queue(tmp_path):
    c = make_client(tmp_path)
    jid = submit(c, "sleep", params={"seconds": 120})
    j = running(c, jid)
    c.app.state.supervisor.stop()
    row = c.app.state.jobs.get(jid)
    assert row["status"] == "queued" and row["attempts"] == 0 and not alive(j["pid"]) and not alive(j["worker_pid"])


def test_per_kind_timeout_kills_the_job(tmp_path):
    c = make_client(tmp_path, sim_timeout_s=2.0)
    jid = submit(c, "sleep", params={"seconds": 60})
    j = running(c, jid)
    done = wait_job(c, jid, timeout=60)
    assert done["status"] == "failed" and "timeout" in done["error"] and "2 s" in done["error"]
    wait_for(lambda: not alive(j["pid"]), 10)


def test_blas_thread_cap_and_private_scratch(tmp_path):
    c = make_client(tmp_path, worker_threads=1)
    jid = submit(c, "sleep", params={"seconds": 2})
    running(c, jid)
    scratch = tmp_path / "data" / "scratch" / f"job-{jid}"
    assert_private_paths([scratch])
    j = wait_job(c, jid)
    assert j["result"]["omp"] == "1"
    if os.name != "nt":
        assert j["result"]["scratch_mode"] == "0o700"
    assert not os.path.exists(j["result"]["scratch"])  # plaintext marker was removed with the job
    assert Settings(data_dir=tmp_path, workers=2, ingest_workers=2).blas_threads() >= 1


def test_custom_entry_points_are_disabled_in_production_settings(tmp_path):
    c = make_client(tmp_path, allow_test_jobs=False)
    with pytest.raises(ValueError):
        c.app.state.jobs.submit("simulation", entry="fdt_api.testing_jobs:sleep")
    with pytest.raises(ValueError):
        c.app.state.jobs.submit("simulation", entry="os:system")


def test_job_log_endpoint_tail_encryption_and_ownership(tmp_path, phantom_files):
    c = make_client(tmp_path)
    sid, job = ingest(c, [phantom_files["nifti"]])
    jid = c.app.state.store.study_row(sid)["ingestion_job_id"]
    r = c.get(f"{API}/jobs/{jid}/log")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert "stage: ingesting" in r.text and "verified 1 original(s)" in r.text and "job process finished: succeeded" in r.text
    assert len(c.get(f"{API}/jobs/{jid}/log?tail=3").text.strip().splitlines()) == 3
    assert c.get(f"{API}/jobs/{jid}/log?tail=0").status_code == 422
    segs = list((tmp_path / "data" / "studies" / sid / "logs" / jid).iterdir())
    assert segs and all(p.name.endswith(".log.enc") and p.read_bytes()[:4] == b"FDTE" for p in segs)
    assert b"stage:" not in b"".join(p.read_bytes() for p in segs)
    from conftest import as_user
    assert as_user(c, "stranger").get(f"{API}/jobs/{jid}/log").status_code == 404


def test_ensemble_checkpoint_resume_after_kill9(tmp_path, phantom_files):
    c = make_client(tmp_path, lease_s=3.0, heartbeat_s=0.3)
    sid, job = ingest(c, [phantom_files["nifti"]])
    N = 24
    r = run_sim(c, sid, ensemble_samples=N)
    assert r.status_code == 202
    jid, sim = r.json()["job_id"], r.json()["simulation_id"]
    ckpt = tmp_path / "data" / "studies" / sid / "simulations" / f"{sim}.ckpt"

    def n_ckpt():
        return len(list(ckpt.glob("sample-*.npz.enc"))) if ckpt.is_dir() else 0

    wait_for(lambda: n_ckpt() >= 2, 180, 0.02)
    j = c.app.state.jobs.get(jid)
    assert j["status"] == "running"
    os.kill(j["worker_pid"], HARD_KILL)  # crash mid-ensemble
    killed_at = n_ckpt()
    assert 2 <= killed_at < N
    done = wait_job(c, jid, timeout=60)
    assert done["status"] == "failed" and "worker lost" in done["error"]
    survived = n_ckpt()
    assert survived >= killed_at  # checkpoints survive the crash
    assert c.post(f"{API}/jobs/{jid}/retry").status_code == 200
    j2 = wait_job(c, jid, timeout=300)
    assert j2["status"] == "succeeded", j2
    log = c.get(f"{API}/jobs/{jid}/log?tail=5000").text
    line = [l for l in log.splitlines() if "ensemble finished:" in l][-1]
    solved, resumed = int(line.split(": ")[-1].split(" sample")[0]), int(line.split(", ")[1].split(" resumed")[0])
    assert resumed >= survived and solved + resumed == N and solved < N  # the retry resumed instead of restarting
    s = c.get(f"{API}/studies/{sid}/simulations/{sim}").json()
    assert s["status"] == "succeeded" and s["ensemble"]["n_samples"] == N
    assert not ckpt.exists()  # checkpoints are removed after a successful publish
    assert c.post(f"{API}/jobs/{jid}/retry").status_code == 409  # only failed jobs can be retried
