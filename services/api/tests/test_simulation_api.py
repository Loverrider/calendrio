import json
import threading
import time

import numpy as np
import pytest

from conftest import CHIN_CENTER, ingest, layer, make_client, run_sim, wait_job
from fdt_api import glb
from fdt_schema import SimulationSummary, StudyManifest

API = "/api/v1"


@pytest.fixture(scope="module")
def defaults(shared):
    c, sid = shared["client"], shared["study_id"]
    return c.get(f"{API}/studies/{sid}/procedures/genioplasty/defaults").json()


def test_defaults_available_near_chin(defaults):
    assert defaults["available"] is True and defaults["reason"] is None
    assert defaults["basis"] == "HEURISTIC_UNREVIEWED"
    p = np.array(defaults["plan"]["plane_point_mm"])
    assert np.linalg.norm(p - np.array(CHIN_CENTER)) < 20.0, p
    assert set(defaults["plan"]) == {"plane_point_mm", "plane_normal", "translation_mm", "rotation_deg", "roi_radius_mm"}


def test_defaults_unavailable_without_bone(tmp_path, phantom_files):
    import SimpleITK as sitk
    import numpy as np
    from fdt_ingestion import synthetic as syn
    vol, labels, geom = syn.make_head_phantom(shape_zyx=(40, 48, 40), spacing=(3, 3, 3))
    vol = np.where(vol > 200, 40, vol).astype(np.int16)  # no bone-density voxels
    p = syn.write_nifti(vol, geom, tmp_path / "softonly.nii.gz")
    c = make_client(tmp_path)
    sid, job = ingest(c, [p])
    assert job["status"] == "succeeded"
    d = c.get(f"{API}/studies/{sid}/procedures/genioplasty/defaults").json()
    assert d["available"] is False and d["plan"] is None and d["reason"]
    plan = {"plane_point_mm": [0, 0, 0], "plane_normal": [0, 0, -1], "translation_mm": [0, -5, 0],
            "rotation_deg": [0, 0, 0], "roi_radius_mm": 30}
    r = run_sim(c, sid, plan=plan)
    assert r.status_code == 409 and "not available" in r.json()["detail"]


def _run(shared, defaults, **over):
    c, sid = shared["client"], shared["study_id"]
    r = run_sim(c, sid, plan=over.pop("plan", defaults["plan"]), **over)
    assert r.status_code == 202, r.text
    body = r.json()
    job = wait_job(c, body["job_id"])
    return body, job


@pytest.fixture(scope="module")
def sim(shared, defaults):
    body, job = _run(shared, defaults)
    assert job["status"] == "succeeded", job
    c, sid = shared["client"], shared["study_id"]
    summ = c.get(f"{API}/studies/{sid}/simulations/{body['simulation_id']}").json()
    return body, summ


def test_summary_complete_and_converged(shared, sim):
    body, s = sim
    m = SimulationSummary.model_validate(s)
    assert m.status == "succeeded" and m.simulation_id == body["simulation_id"] and m.data_status.value == "ESTIMATED"
    assert m.solver.converged and m.solver.n_nodes > 0 and m.solver.n_tets > 0 and m.solver.iterations >= 1
    assert m.solver.final_residual is not None and m.solver.wall_time_s >= 0 and m.solver.n_free_dofs > 0
    assert m.quality.inverted_elements_after == 0 and m.quality.min_detJ_after > 0
    assert m.quality.min_scaled_jacobian_before is not None
    assert m.displacement_stats_mm.max > 0 and m.displacement_stats_mm.p95 <= m.displacement_stats_mm.max
    assert m.ensemble is None and m.material_model == "linear"
    assert {x.label for x in m.materials} == {"bone", "soft"} and all(x.basis == "LITERATURE" for x in m.materials)
    assert not any(x.patient_specific for x in m.materials)
    w = " | ".join(m.warnings)
    for needle in ["Not clinically validated", "literature values, not patient-specific", "Perfectly bonded tissue",
                   "immediate mechanical deformation only", "Computational domain truncated",
                   "Bone surface is shown with the segment moved rigidly"]:
        assert needle in w, needle
    assert "Ensemble varies material parameters only" not in w
    assert m.domain and m.domain["n_artificially_fixed_nodes"] > 0 and m.domain["margin_mm"] == 60.0
    # appended to the manifest
    mf = StudyManifest.model_validate(shared["client"].get(f"{API}/studies/{shared['study_id']}").json())
    assert any(x.simulation_id == body["simulation_id"] for x in mf.simulations)
    assert set(m.deformed_layer_ids) == {layer(s_m := shared["manifest"], "skin")["id"], layer(s_m, "bone")["id"]}


def _load(shared, sim_id, layer_id):
    c, sid = shared["client"], shared["study_id"]
    r = c.get(f"{API}/studies/{sid}/simulations/{sim_id}/layers/{layer_id}/mesh")
    assert r.status_code == 200 and r.headers["content-type"] == "model/gltf-binary"
    doc, binb = glb.parse_glb(r.content)
    prim = doc["meshes"][0]["primitives"][0]
    attrs = {k: glb.read_accessor(doc, binb, i) for k, i in prim["attributes"].items()}
    attrs["indices"] = glb.read_accessor(doc, binb, prim["indices"]).astype(np.int64).reshape(-1, 3)
    return doc, prim, attrs


def _orig(shared, layer_id):
    r = shared["client"].get(f"{API}/studies/{shared['study_id']}/layers/{layer_id}/mesh")
    doc, binb = glb.parse_glb(r.content)
    p = doc["meshes"][0]["primitives"][0]
    return glb.read_accessor(doc, binb, p["attributes"]["POSITION"]), glb.read_accessor(doc, binb, p["indices"]).reshape(-1, 3)


def test_deformed_skin_glb_contract(shared, sim, defaults):
    body, s = sim
    skin = layer(shared["manifest"], "skin")
    doc, prim, a = _load(shared, body["simulation_id"], skin["id"])
    v0, f0 = _orig(shared, skin["id"])
    assert len(a["POSITION"]) == len(v0) and np.array_equal(a["indices"], f0)  # same count, order, faces
    assert "_DISPLACEMENT" in prim["attributes"] and "_UNCERTAINTY" not in prim["attributes"]
    acc = doc["accessors"][prim["attributes"]["_DISPLACEMENT"]]
    assert acc["type"] == "VEC3" and acc["componentType"] == 5126 and acc["count"] == len(v0)
    np.testing.assert_allclose(a["POSITION"] - v0, a["_DISPLACEMENT"], atol=1e-4)
    mag = np.linalg.norm(a["_DISPLACEMENT"], axis=1)
    t = np.linalg.norm(defaults["plan"]["translation_mm"])
    assert mag.max() <= t * 1.05 and mag.max() > 0.5 * t
    # displacement concentrated at the chin: the largest displacements are close to the chin, far skin barely moves
    ds = np.linalg.norm(v0 - np.array(CHIN_CENTER), axis=1)
    assert ds[mag > 0.5 * t].max() < 70.0
    assert mag[ds > 100].max() < 0.1 * t
    n = a["NORMAL"]
    assert np.allclose(np.linalg.norm(n, axis=1), 1, atol=1e-3)
    pmin = doc["accessors"][prim["attributes"]["POSITION"]]["min"]
    np.testing.assert_allclose(pmin, a["POSITION"].min(0), atol=1e-4)


def test_deformed_bone_rigid_motion(shared, sim, defaults):
    body, s = sim
    bone = layer(shared["manifest"], "bone")
    doc, prim, a = _load(shared, body["simulation_id"], bone["id"])
    v0, f0 = _orig(shared, bone["id"])
    assert np.array_equal(a["indices"], f0)
    disp = a["POSITION"] - v0
    np.testing.assert_allclose(disp, a["_DISPLACEMENT"], atol=1e-4)
    plan = defaults["plan"]
    d = v0.astype(float) - np.array(plan["plane_point_mm"])
    seg = (d @ np.array(plan["plane_normal"]) > 0) & (np.linalg.norm(d, axis=1) <= plan["roi_radius_mm"])
    assert seg.any() and (~seg).any()
    t = np.array(plan["translation_mm"])
    np.testing.assert_allclose(disp[seg], np.tile(t, (seg.sum(), 1)), atol=1e-4)  # exactly the rigid motion
    assert np.abs(disp[~seg]).max() < 1e-6


def test_ensemble_run_has_uncertainty(shared, defaults):
    body, job = _run(shared, defaults, ensemble_samples=3)
    assert job["status"] == "succeeded", job
    c, sid = shared["client"], shared["study_id"]
    s = SimulationSummary.model_validate(c.get(f"{API}/studies/{sid}/simulations/{body['simulation_id']}").json())
    assert s.ensemble and s.ensemble.n_samples == 3 and s.ensemble.max_std_mm is not None and s.ensemble.max_std_mm >= 0
    assert any("Ensemble varies material parameters only" in w and "underestimates true uncertainty" in w for w in s.warnings)
    skin = layer(shared["manifest"], "skin")
    doc, prim, a = _load(shared, body["simulation_id"], skin["id"])
    acc = doc["accessors"][prim["attributes"]["_UNCERTAINTY"]]
    assert acc["type"] == "SCALAR" and acc["componentType"] == 5126 and acc["count"] == len(a["POSITION"])
    assert a["_UNCERTAINTY"].max() == pytest.approx(s.ensemble.max_std_mm, rel=1e-4) and a["_UNCERTAINTY"].max() > 0
    assert (a["_UNCERTAINTY"] >= 0).all()


def test_invalid_plan_fails_without_published_mesh(shared, defaults):
    plan = dict(defaults["plan"], plane_point_mm=[2.5, -54.0, -160.0], plane_normal=[0, 0, -1])
    body, job = _run(shared, defaults, plan=plan)
    assert job["status"] == "failed"
    assert "plane_point_mm" in job["error"] and "far" in job["error"]
    c, sid = shared["client"], shared["study_id"]
    s = c.get(f"{API}/studies/{sid}/simulations/{body['simulation_id']}").json()
    assert s["status"] == "failed" and s["deformed_layer_ids"] == []
    for l in ("skin", "bone"):
        r = c.get(f"{API}/studies/{sid}/simulations/{body['simulation_id']}/layers/{layer(shared['manifest'], l)['id']}/mesh")
        assert r.status_code == 404
    mf = c.get(f"{API}/studies/{sid}").json()
    assert all(x["simulation_id"] != body["simulation_id"] for x in mf["simulations"])


def test_whole_bone_segment_fails_with_helpful_message(shared, defaults):
    plan = dict(defaults["plan"], plane_point_mm=[2.5, -54.0, 150.0], plane_normal=[0, 0, -1], roi_radius_mm=300)
    body, job = _run(shared, defaults, plan=plan)
    assert job["status"] == "failed" and "ENTIRE bone" in job["error"]


def test_dof_guard_asks_for_larger_edge(shared, defaults):
    st = shared["client"].app.state.settings
    old = st.max_dofs_linear
    st.max_dofs_linear = 500
    try:
        body, job = _run(shared, defaults, target_edge_mm=6.0)
        assert job["status"] == "failed"
        assert "increase target_edge_mm" in job["error"].lower() or "Increase target_edge_mm" in job["error"]
        assert "free degrees of freedom" in job["error"] and "never coarsened silently" in job["error"]
        # neo-Hookean gets a third of the linear limit
        assert st.max_dofs("neo_hookean") == 166
    finally:
        st.max_dofs_linear = old


def test_request_validation(shared, defaults):
    c, sid = shared["client"], shared["study_id"]
    bad = dict(defaults["plan"], translation_mm=[0, -50, 0])
    r = run_sim(c, sid, plan=bad)
    assert r.status_code == 422 and "translation" in r.text
    r = run_sim(c, sid, plan=defaults["plan"], material_model="ogden")
    assert r.status_code == 422
    r = run_sim(c, sid, plan=defaults["plan"], ensemble_samples=-1)
    assert r.status_code == 422
    assert c.post(f"{API}/studies/{sid}/simulations", json={"procedure": "genioplasty"}).status_code == 422
    r = run_sim(c, sid, plan=dict(defaults["plan"], basis="HEURISTIC_UNREVIEWED"))  # tolerant of the echoed key
    assert r.status_code == 202
    wait_job(c, r.json()["job_id"])


def test_originals_unchanged_after_everything(shared):
    import hashlib
    # ADAPTED for encryption at rest: compare the DECRYPTED plaintext with the sha256 recorded at upload.
    store = shared["client"].app.state.store
    sid = shared["study_id"]
    recorded = {r["file"]: r["sha256"] for r in store.study_meta(sid)["originals"]}
    odir = shared["data"] / "studies" / sid / "originals"
    for p in odir.iterdir():
        logical = "originals/" + p.name[: -len(".enc")]
        assert recorded[logical] == hashlib.sha256(b"".join(store.iter_chunks(sid, logical))).hexdigest()
        assert (p.stat().st_mode & 0o222) == 0


def _submit_test_job(c, entry, kind="simulation", study_id=None, **params):
    c.app.state.supervisor.ensure_started()
    return c.app.state.jobs.submit(kind, study_id=study_id, owner_id=c.app.state.auth.user_by_name("clin")["id"], params=params,
                                   entry=f"fdt_api.testing_jobs:{entry}")


def test_cancel_queued_job(tmp_path, phantom_files):
    # ADAPTED: jobs run in separate worker PROCESSES now, so the blocker is a diagnostic job body (testing_jobs.sleep)
    # instead of an in-process lambda holding a thread; the asserted behaviour is unchanged.
    c = make_client(tmp_path, workers=1)
    sid, job = ingest(c, [phantom_files["nifti"]])
    assert job["status"] == "succeeded"
    jobs = c.app.state.jobs
    blocker = _submit_test_job(c, "sleep", study_id=sid, seconds=4)
    deadline = time.time() + 30
    while jobs.get(blocker)["status"] != "running" and time.time() < deadline:
        time.sleep(0.02)
    d = c.get(f"{API}/studies/{sid}/procedures/genioplasty/defaults").json()
    r = run_sim(c, sid, plan=d["plan"])
    assert r.status_code == 202
    jid = r.json()["job_id"]
    assert c.get(f"{API}/jobs/{jid}").json()["status"] == "queued"
    cj = c.post(f"{API}/jobs/{jid}/cancel").json()
    assert cj["status"] == "cancelled"
    assert wait_job(c, blocker)["status"] == "succeeded"
    time.sleep(0.5)
    assert c.get(f"{API}/jobs/{jid}").json()["status"] == "cancelled"  # never started
    assert c.get(f"{API}/studies/{sid}/simulations/{r.json()['simulation_id']}").status_code == 404


def test_cancel_running_job_between_stages(tmp_path):
    c = make_client(tmp_path)
    jid = _submit_test_job(c, "sleep", seconds=30)
    deadline = time.time() + 30
    while c.app.state.jobs.get(jid)["status"] != "running" and time.time() < deadline:
        time.sleep(0.05)
    assert c.post(f"{API}/jobs/{jid}/cancel").json()["status"] in ("running", "cancelled")
    assert wait_job(c, jid)["status"] == "cancelled"


def test_job_exception_becomes_readable_failure(tmp_path):
    c = make_client(tmp_path)
    jid = _submit_test_job(c, "boom")
    j = wait_job(c, jid)
    assert j["status"] == "failed" and "KeyError" in j["error"] and "Traceback" not in j["error"]


def test_restart_recovery_marks_interrupted_jobs_failed(tmp_path):
    # ADAPTED: job records live in SQLite now. A job left `running` by a dead worker (expired lease) is failed after a restart;
    # a job that was only `queued` is NOT lost any more: it stays queued and runs (new requirement of the durable queue).
    c = make_client(tmp_path, embed_workers=False)
    db = c.app.state.store.db
    uid = c.app.state.auth.user_by_name("clin")["id"]
    jid_run, jid_q, jid_ok = ("a" * 8 + f"-0000-4000-8000-{i * 12}" for i in "123")
    for jid, status, lease in [(jid_run, "running", time.time() - 60), (jid_q, "queued", None), (jid_ok, "succeeded", None)]:
        db.run("INSERT INTO jobs(job_id,kind,status,progress,stage,params_json,owner_id,created_at,updated_at,lease_expires,"
               "attempts,max_attempts) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
               (jid, "simulation", status, 0.4, "solving", "{}", uid, "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00",
                lease, 1 if status == "running" else 0, 1))
    c2 = make_client(tmp_path, embed_workers=False)  # new process state, same data dir + DB
    c2.app.state.jobs.reap_expired()
    j = c2.get(f"{API}/jobs/{jid_run}").json()
    assert j["status"] == "failed" and "worker lost" in j["error"]
    assert c2.get(f"{API}/jobs/{jid_q}").json()["status"] == "queued"
    assert c2.get(f"{API}/jobs/{jid_ok}").json()["status"] == "succeeded"
