import shutil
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


def make_client(tmp_path: Path, **kw) -> TestClient:
    kw.setdefault("web_dist", tmp_path / "no-web")
    st = Settings(data_dir=tmp_path / "data", **kw)
    return TestClient(create_app(st))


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
    client = make_client(tmp)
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
