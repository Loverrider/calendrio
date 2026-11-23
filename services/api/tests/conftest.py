import base64
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fdt_api.app import create_app
from fdt_api.config import Settings
from fdt_ingestion import synthetic as syn

# Whole-head phantom, 2 mm voxels (fast): geometry of fdt_ingestion.synthetic.make_head_phantom
SHAPE = (72, 84, 72)
SPACING = (2.0, 2.0, 2.0)
# chin centre of the phantom (world LPS mm): x = 2.5, y = -7.5 - 0.6*76 - 1, z = 40 - 0.4*66 - 26 + 6
CHIN_CENTER = (2.5, -54.1, -6.4)


MASTER_KEY = base64.b64encode(hashlib.sha256(b"fdt-test-master-key").digest()).decode()
PW = "correct-horse-battery-1"
_APPS: list = []  # (app, persistent)


def assert_private_paths(paths: list[Path]) -> None:
    if os.name != "nt":
        for p in paths:
            assert not (p.stat().st_mode & 0o077), p
        return

    script = r"""
$ErrorActionPreference = 'Stop'
$sidType = [System.Security.Principal.SecurityIdentifier]
$locations = ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())
function Read-AccessRules($acl) {
    $acl.GetAccessRules($true, $true, $sidType) |
        Where-Object AccessControlType -eq 'Allow' |
        ForEach-Object { $_.IdentityReference.Value }
}
$private = [System.IO.Directory]::GetAccessControl($locations.reference)
$trusted = @(Read-AccessRules $private)
if (!$private.AreAccessRulesProtected -or !$trusted -or ($trusted | Where-Object { $_ -in @('S-1-1-0', 'S-1-5-11', 'S-1-5-32-545') })) {
    throw 'The private reference directory has an unrestricted ACL'
}
foreach ($path in $locations.paths) {
    $acl = if ([System.IO.Directory]::Exists($path)) {
        [System.IO.Directory]::GetAccessControl($path)
    } else {
        [System.IO.File]::GetAccessControl($path)
    }
    $allowed = @(Read-AccessRules $acl)
    if (!$allowed -or ($allowed | Where-Object { $_ -notin $trusted })) {
        throw "Unexpected access rule on $path"
    }
}
"""
    code = base64.b64encode(script.encode("utf-16-le")).decode()
    with tempfile.TemporaryDirectory(prefix=".acl-reference-", dir=paths[0].parent) as reference:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", code],
            input=json.dumps({"reference": reference, "paths": [str(p) for p in paths]}),
            capture_output=True, text=True, timeout=20)
    if completed.returncode != 0:
        pytest.fail(completed.stderr)


def new_user(client: TestClient, username: str, role: str = "clinician", password: str = PW) -> str:
    """Create the account (directly in the DB, as the admin CLI would) and return its user id."""
    return client.app.state.auth.create_user(username, password, role)


def login(client: TestClient, username: str, password: str = PW) -> dict:
    """Real login through the API; returns the Authorization header dict."""
    r = TestClient(client.app).post("/api/v1/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def anon(client: TestClient) -> TestClient:
    return TestClient(client.app)


def as_user(client: TestClient, username: str, role: str = "clinician") -> TestClient:
    """A second TestClient on the same app, logged in as ``username`` (created if needed)."""
    if client.app.state.auth.user_by_name(username) is None:
        new_user(client, username, role)
    c = TestClient(client.app)
    c.headers.update(login(client, username))
    return c


def make_client(tmp_path: Path, *, user: str = "clin", role: str = "clinician", persistent: bool = False, **kw) -> TestClient:
    """App with encryption + auth REQUIRED (the defaults); the returned client is logged in as ``user`` (a clinician)."""
    kw.setdefault("web_dist", tmp_path / "no-web")
    kw.setdefault("master_key_env", MASTER_KEY)
    kw.setdefault("allow_test_jobs", True)
    st = Settings(data_dir=tmp_path / "data", **kw)
    app = create_app(st)
    _APPS.append((app, persistent))
    c = TestClient(app)
    if st.auth_mode == "required":
        if app.state.auth.user_by_name(user) is None:
            new_user(c, user, role)
        c.headers.update(login(c, user))
    return c


@pytest.fixture(autouse=True)
def _close_apps_after_test():
    yield
    for app, persistent in list(_APPS):
        if not persistent:
            app.state.close()
            _APPS.remove((app, persistent))


@pytest.fixture(scope="session", autouse=True)
def _close_all_apps():
    yield
    for app, _p in _APPS:
        app.state.close()


def wait_job(client: TestClient, job_id: str, timeout: float = 240.0, headers=None) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/v1/jobs/{job_id}", headers=headers or {}).json()
        if j["status"] in ("succeeded", "failed", "cancelled"):
            return j
        time.sleep(0.1)
    raise TimeoutError(job_id)


@pytest.fixture(scope="session")
def phantom_files(tmp_path_factory):
    d = tmp_path_factory.mktemp("phantom")
    vol, labels, geom = syn.make_head_phantom(shape_zyx=SHAPE, spacing=SPACING)
    nii = syn.write_nifti(vol, geom, d / "phantom_ct.nii.gz")
    dcm_dir = d / "dicom"
    syn.write_dicom_series(vol, geom, dcm_dir, modality="CT")
    zpath = d / "phantom_ct_dicom.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(dcm_dir.glob("*")):
            z.write(f, f"dicom/{f.name}")
    return {"nifti": nii, "zip": zpath, "dicom_dir": dcm_dir, "labels": labels, "geom": geom}


def upload(client, paths, headers=None, names=None):
    files = []
    for i, p in enumerate(paths):
        files.append(("files", ((names[i] if names else Path(p).name), open(p, "rb"), "application/octet-stream")))
    try:
        return client.post("/api/v1/studies", files=files, headers=headers or {})
    finally:
        for _n, (_a, fh, _c) in files:
            fh.close()


def ingest(client, paths, names=None, headers=None):
    r = upload(client, paths, headers, names)
    assert r.status_code == 202, r.text
    body = r.json()
    job = wait_job(client, body["job_id"], headers=headers)
    return body["study_id"], job


@pytest.fixture(scope="session")
def shared(tmp_path_factory, phantom_files):
    """One app + one ingested NIfTI study shared by the read-only / simulation tests."""
    tmp = tmp_path_factory.mktemp("shared")
    client = make_client(tmp, persistent=True)
    study_id, job = ingest(client, [phantom_files["nifti"]])
    assert job["status"] == "succeeded", job
    manifest = client.get(f"/api/v1/studies/{study_id}").json()
    return {"client": client, "study_id": study_id, "manifest": manifest, "tmp": tmp,
            "data": tmp / "data", "nifti": phantom_files["nifti"]}


def layer(manifest, structure):
    return next(l for l in manifest["layers"] if l["structure"] == structure and l["data_status"] != "MISSING")


def run_sim(client, study_id, plan=None, **over):
    body = {"procedure": "genioplasty", "material_model": "linear", "ensemble_samples": 0, "target_edge_mm": 8.0}
    if plan is None:
        d = client.get(f"/api/v1/studies/{study_id}/procedures/genioplasty/defaults").json()
        plan = d["plan"]
    body["plan"] = plan
    body.update(over)
    r = client.post(f"/api/v1/studies/{study_id}/simulations", json=body)
    return r
