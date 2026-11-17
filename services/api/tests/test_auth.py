import hashlib
import time

import pytest
from fastapi.testclient import TestClient

from conftest import PW, anon, as_user, ingest, layer, login, make_client, new_user, run_sim, upload, wait_job
from fdt_api import auth as authmod

API = "/api/v1"


@pytest.fixture(scope="module")
def world(tmp_path_factory, phantom_files):
    tmp = tmp_path_factory.mktemp("authworld")
    alice = make_client(tmp, user="alice", persistent=True)
    sid, job = ingest(alice, [phantom_files["nifti"]])
    assert job["status"] == "succeeded"
    ingest_job = alice.app.state.store.study_row(sid)["ingestion_job_id"]
    users = {"alice": alice}
    for name, role in [("bob", "clinician"), ("carol", "clinician"), ("dave", "clinician"), ("vera", "viewer"), ("root", "admin"),
                       ("wendy", "viewer")]:
        users[name] = as_user(alice, name, role)
    # shares: carol read, dave write, vera read, wendy WRITE grant but viewer role (must be capped to read)
    for who, perm in [("carol", "read"), ("dave", "write"), ("vera", "read"), ("wendy", "write")]:
        r = alice.post(f"{API}/studies/{sid}/shares", json={"username": who, "permission": perm})
        assert r.status_code == 201, r.text
    m = alice.get(f"{API}/studies/{sid}").json()
    return {"sid": sid, "users": users, "app": alice.app, "ingest_job": ingest_job, "skin": layer(m, "skin")["id"], "tmp": tmp,
            "nifti": phantom_files["nifti"]}


def _cheap_study(client, tmp_path):
    bad = tmp_path / "junk.bin"
    bad.write_bytes(b"not an image" * 10)
    r = upload(client, [bad])
    assert r.status_code == 202
    wait_job(client, r.json()["job_id"])
    return r.json()["study_id"]


def _ops(c, w, plan):
    """Run the seven operations of the matrix and return their status codes (study delete excluded: separate test)."""
    sid, jid, skin = w["sid"], w["ingest_job"], w["skin"]
    return {
        "list": (c.get(f"{API}/studies"), lambda r: sid in [s["study_id"] for s in r.json()] if r.status_code == 200 else None),
        "manifest": (c.get(f"{API}/studies/{sid}"), None),
        "mesh": (c.get(f"{API}/studies/{sid}/layers/{skin}/mesh"), None),
        "simulate": (c.post(f"{API}/studies/{sid}/simulations", json={"procedure": "genioplasty", "material_model": "linear",
                                                                       "ensemble_samples": 0, "target_edge_mm": 8.0, "plan": plan}), None),
        "job": (c.get(f"{API}/jobs/{jid}"), None),
        "log": (c.get(f"{API}/jobs/{jid}/log"), None),
    }


@pytest.fixture(scope="module")
def plan(world):
    return world["users"]["alice"].get(f"{API}/studies/{world['sid']}/procedures/genioplasty/defaults").json()["plan"]


def _codes(c, w, plan):
    out = {k: v[0].status_code for k, v in _ops(c, w, plan).items()}
    return out


def _cancel_sims(c, w):
    for j in w["app"].state.jobs.jobs_of_study(w["sid"]):
        if j["kind"] == "simulation" and j["status"] in ("queued", "running"):
            w["app"].state.jobs.cancel(j["job_id"])


def test_matrix_anonymous_and_wrong_token(world, plan):
    a = anon(world["users"]["alice"])
    assert set(_codes(a, world, plan).values()) == {401}
    for bad in ("Bearer nope", "Bearer ", "Basic abc", "bearer fdt_" + "A" * 43):
        c = TestClient(world["app"])
        assert set(_codes(c, world, plan).values()) == {401}, bad
        c.headers["Authorization"] = bad
        assert set(_codes(c, world, plan).values()) == {401}, bad
    r = a.get(f"{API}/studies")
    assert r.headers["www-authenticate"] == "Bearer"
    assert a.get(f"{API}/health").status_code == 200 and a.get(f"{API}/ready").status_code in (200, 503)


def test_matrix_expired_tokens(world, plan):
    app = world["app"]
    for field in ("idle_expires", "abs_expires"):
        c = as_user(world["users"]["alice"], "bob")
        assert c.get(f"{API}/studies").status_code == 200
        tok = c.headers["Authorization"].split()[1]
        app.state.store.db.run(f"UPDATE sessions SET {field}=? WHERE token_hash=?", (time.time() - 5, authmod.token_hash(tok)))
        assert set(_codes(c, world, plan).values()) == {401}, field


def test_matrix_other_user_sees_nothing_and_cannot_tell(world, plan):
    bob = world["users"]["bob"]
    codes = _codes(bob, world, plan)
    assert codes == {"list": 200, "manifest": 404, "mesh": 404, "simulate": 404, "job": 404, "log": 404}
    assert _ops(bob, world, plan)["list"][1](bob.get(f"{API}/studies")) is False
    sid = world["sid"]
    assert bob.delete(f"{API}/studies/{sid}").status_code == 404
    # unauthorised == non-existent, byte for byte
    a = bob.get(f"{API}/studies/{sid}")
    b = bob.get(f"{API}/studies/{'2' * 8}-2222-4222-8222-{'2' * 12}")
    assert a.status_code == b.status_code == 404 and a.json() == b.json()
    assert bob.get(f"{API}/studies/{sid}/shares").status_code == 404
    assert bob.post(f"{API}/studies/{sid}/shares", json={"username": "bob", "permission": "read"}).status_code == 404
    assert bob.get(f"{API}/studies/{sid}/export").status_code == 404
    assert bob.put(f"{API}/studies/{sid}/retention", json={"retain_until": None}).status_code == 404
    assert bob.post(f"{API}/jobs/{world['ingest_job']}/cancel").status_code == 404
    assert any(r["outcome"] == "denied" and r["actor_name"] == "bob" for r in world["app"].state.audit.records(limit=5000))


def test_matrix_shared_read(world, plan):
    carol = world["users"]["carol"]
    codes = _codes(carol, world, plan)
    assert codes == {"list": 200, "manifest": 200, "mesh": 200, "simulate": 403, "job": 200, "log": 200}
    assert _ops(carol, world, plan)["list"][1](carol.get(f"{API}/studies")) is True
    assert carol.delete(f"{API}/studies/{world['sid']}").status_code == 403
    assert carol.get(f"{API}/studies").json()[0]["access"] == "read"
    assert carol.get(f"{API}/studies/{world['sid']}/shares").status_code == 403  # may not manage sharing
    assert carol.post(f"{API}/jobs/{world['ingest_job']}/cancel").status_code == 404  # read grant: may watch, not cancel


def test_matrix_shared_write(world, plan):
    dave = world["users"]["dave"]
    codes = _codes(dave, world, plan)
    assert codes == {"list": 200, "manifest": 200, "mesh": 200, "simulate": 202, "job": 200, "log": 200}
    _cancel_sims(dave, world)
    assert dave.delete(f"{API}/studies/{world['sid']}").status_code == 403  # write grant does not allow deletion
    assert dave.get(f"{API}/studies").json()[0]["access"] == "write"


def test_matrix_viewer_role(world, plan):
    for name in ("vera", "wendy"):  # wendy holds a WRITE grant but the viewer role caps it to read
        v = world["users"][name]
        codes = _codes(v, world, plan)
        assert codes == {"list": 200, "manifest": 200, "mesh": 200, "simulate": 403, "job": 200, "log": 200}, name
        assert v.delete(f"{API}/studies/{world['sid']}").status_code == 403
        assert v.get(f"{API}/studies/{world['sid']}/export").status_code == 403
        assert upload(v, [world["nifti"]]).status_code == 403
        assert v.get(f"{API}/auth/me").json()["role"] == "viewer"
    assert world["users"]["vera"].post(f"{API}/jobs/{world['ingest_job']}/cancel").status_code == 404


def test_matrix_owner_and_admin(world, plan, tmp_path):
    alice, root = world["users"]["alice"], world["users"]["root"]
    assert _codes(alice, world, plan) == {"list": 200, "manifest": 200, "mesh": 200, "simulate": 202, "job": 200, "log": 200}
    _cancel_sims(alice, world)
    # admin: lists everything and may read, but every content access is audited as an admin access
    bob_study = _cheap_study(world["users"]["bob"], tmp_path)
    ids = [s["study_id"] for s in root.get(f"{API}/studies").json()]
    assert world["sid"] in ids and bob_study in ids
    assert root.get(f"{API}/studies/{bob_study}").status_code == 200
    assert root.get(f"{API}/studies/{world['sid']}/layers/{world['skin']}/mesh").status_code == 200
    assert root.get(f"{API}/jobs/{world['ingest_job']}/log").status_code == 200
    acts = [r["action"] for r in world["app"].state.audit.records(limit=5000) if r["role"] == "admin"]
    assert {"admin:manifest_read", "admin:mesh_download", "admin:job_log_read", "admin:list_studies"} <= set(acts)
    # admin may not run simulations on others' studies, but may delete for administration (audited)
    assert root.post(f"{API}/studies/{world['sid']}/simulations", json={"procedure": "genioplasty", "plan": plan}).status_code == 403
    assert root.delete(f"{API}/studies/{bob_study}").status_code == 204
    last = world["app"].state.audit.records(study_id=bob_study)[-1]
    assert last["action"] == "study_erased" and "admin_delete" in last["detail"]
    # non-admin cannot reach the admin API
    assert world["users"]["bob"].get(f"{API}/admin/users").status_code == 403
    assert {u["username"] for u in root.get(f"{API}/admin/users").json()} >= {"alice", "bob", "root"}


def test_owner_delete(world, tmp_path):
    bob = world["users"]["bob"]
    s = _cheap_study(bob, tmp_path)
    assert bob.delete(f"{API}/studies/{s}").status_code == 204
    assert bob.get(f"{API}/studies/{s}").status_code == 404


def test_share_management(world):
    alice = world["users"]["alice"]
    sid = world["sid"]
    assert alice.post(f"{API}/studies/{sid}/shares", json={"username": "ghost", "permission": "read"}).status_code == 404
    assert alice.post(f"{API}/studies/{sid}/shares", json={"username": "alice", "permission": "read"}).status_code == 404
    shares = alice.get(f"{API}/studies/{sid}/shares").json()
    assert {s["username"]: s["permission"] for s in shares} == {"carol": "read", "dave": "write", "vera": "read", "wendy": "write"}
    r = alice.post(f"{API}/studies/{sid}/shares", json={"username": "bob", "permission": "read"})
    assert world["users"]["bob"].get(f"{API}/studies/{sid}").status_code == 200
    assert alice.delete(f"{API}/studies/{sid}/shares/{r.json()['user_id']}").status_code == 204
    assert world["users"]["bob"].get(f"{API}/studies/{sid}").status_code == 404  # revoked at once


# ---------------------------------------------------------------- login, sessions, lockout
def test_no_user_enumeration_and_generic_errors(tmp_path):
    c = make_client(tmp_path)
    a = anon(c)
    r1 = a.post(f"{API}/auth/login", json={"username": "clin", "password": "wrong-password-123"})
    r2 = a.post(f"{API}/auth/login", json={"username": "nobody-here", "password": "wrong-password-123"})
    assert r1.status_code == r2.status_code == 401 and r1.json() == r2.json()
    c.app.state.auth.set_disabled("clin", True)
    r3 = a.post(f"{API}/auth/login", json={"username": "clin", "password": PW})
    assert r3.status_code == 401 and r3.json() == r1.json()  # disabled looks like a wrong password too


def test_lockout_after_failures_applies_equally_to_unknown_users(tmp_path):
    c = make_client(tmp_path, login_max_failures=3, login_window_s=60)
    a = anon(c)
    for _ in range(3):
        assert a.post(f"{API}/auth/login", json={"username": "clin", "password": "bad-password-xyz"}).status_code == 401
    r = a.post(f"{API}/auth/login", json={"username": "clin", "password": PW})  # even the right password is refused now
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    for _ in range(3):
        a.post(f"{API}/auth/login", json={"username": "ghost", "password": "bad-password-xyz"})
    r = a.post(f"{API}/auth/login", json={"username": "ghost", "password": "bad-password-xyz"})
    assert r.status_code == 429 and r.json() == a.post(f"{API}/auth/login", json={"username": "clin", "password": PW}).json()
    # the lockout expires
    c.app.state.store.db.run("UPDATE login_attempts SET ts=ts-100")
    assert a.post(f"{API}/auth/login", json={"username": "clin", "password": PW}).status_code == 200
    # success resets the counter
    assert a.post(f"{API}/auth/login", json={"username": "clin", "password": "bad-password-xyz"}).status_code == 401
    assert a.post(f"{API}/auth/login", json={"username": "clin", "password": PW}).status_code == 200
    assert any(r["action"] == "login_locked" for r in c.app.state.audit.records())


def test_logout_revokes_token_and_only_hash_is_stored(tmp_path):
    c = make_client(tmp_path)
    tok = c.headers["Authorization"].split()[1]
    row = c.app.state.store.db.one("SELECT * FROM sessions")
    assert row["token_hash"] == hashlib.sha256(tok.encode()).hexdigest() and tok not in str(dict(row))
    assert c.get(f"{API}/studies").status_code == 200
    assert c.post(f"{API}/auth/logout").status_code == 204
    assert c.get(f"{API}/studies").status_code == 401  # revoked server-side, not just forgotten by the client
    assert c.get(f"{API}/auth/me").status_code == 401


def test_password_change_revokes_all_sessions(tmp_path):
    c = make_client(tmp_path)
    c2 = as_user(c, "clin")  # second session of the same user
    assert c2.get(f"{API}/studies").status_code == 200
    r = c.post(f"{API}/auth/password", json={"current_password": "wrong-password-1", "new_password": "another-long-password-9"})
    assert r.status_code == 403
    r = c.post(f"{API}/auth/password", json={"current_password": PW, "new_password": "short"})
    assert r.status_code == 422
    r = c.post(f"{API}/auth/password", json={"current_password": PW, "new_password": "another-long-password-9"})
    assert r.status_code == 200
    assert c2.get(f"{API}/studies").status_code == 401 and c.get(f"{API}/studies").status_code == 401
    assert anon(c).get(f"{API}/studies", headers={"Authorization": "Bearer " + r.json()["token"]}).status_code == 200
    assert anon(c).post(f"{API}/auth/login", json={"username": "clin", "password": PW}).status_code == 401


def test_disable_or_role_change_revokes_sessions(tmp_path):
    c = make_client(tmp_path)
    c2 = as_user(c, "other", "clinician")
    c.app.state.auth.set_role("other", "viewer")
    assert c2.get(f"{API}/studies").status_code == 401
    c3 = as_user(c, "other")
    assert c3.get(f"{API}/auth/me").json()["role"] == "viewer"
    c.app.state.auth.set_disabled("other", True)
    assert c3.get(f"{API}/studies").status_code == 401


def test_password_policy_and_hashing(tmp_path):
    c = make_client(tmp_path)
    svc = c.app.state.auth
    for pw in ("short1!", "password123456", "aaaaaaaaaaaaaaaa", "qwertyuiop", "Administrator", "Password1234!"):
        with pytest.raises(authmod.PasswordPolicyError):
            svc.create_user("newuser1", pw, "viewer")
    with pytest.raises(authmod.AuthError):
        svc.create_user("x", PW, "viewer")  # bad username
    with pytest.raises(authmod.AuthError):
        svc.create_user("okname", PW, "superuser")  # bad role
    svc.create_user("okname", PW, "viewer")
    assert svc.user_by_name("okname")["password_hash"].startswith("$argon2id$")
    assert svc.user_by_name("OKNAME")["username"] == "okname"  # case-insensitive unique


def test_bootstrap_admin_from_env_and_no_default_password(tmp_path, monkeypatch):
    monkeypatch.setenv("FDT_BOOTSTRAP_ADMIN_PASSWORD", "bootstrap-secret-pw-1")
    c = make_client(tmp_path, auth_mode="required", bootstrap_admin_user="firstadmin", user="extra1", role="viewer")
    admin = anon(c)
    r = admin.post(f"{API}/auth/login", json={"username": "firstadmin", "password": "bootstrap-secret-pw-1"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "admin"
    monkeypatch.delenv("FDT_BOOTSTRAP_ADMIN_PASSWORD")
    # no bootstrap configured and no users: nobody can log in with any default
    c2 = make_client(tmp_path / "second", user="extra2", role="viewer")
    for u, p in [("admin", "admin"), ("admin", "changeme123456"), ("demo", ""), ("root", "root")]:
        assert anon(c2).post(f"{API}/auth/login", json={"username": u, "password": p}).status_code == 401


def test_demo_user_cannot_log_in_even_in_required_mode(tmp_path):
    c = make_client(tmp_path)
    c.app.state.auth.demo_principal()  # as created by a previous demo-mode run on the same DB
    assert anon(c).post(f"{API}/auth/login", json={"username": "demo", "password": ""}).status_code == 401


def test_request_body_limits_and_validation(tmp_path):
    c = make_client(tmp_path, max_json_kb=4)
    big = {"username": "x" * 10, "password": "p" * 5000}
    r = anon(c).post(f"{API}/auth/login", json=big)
    assert r.status_code == 413
    assert anon(c).post(f"{API}/auth/login", content=b"{" * 10, headers={"content-type": "application/json"}).status_code == 422
