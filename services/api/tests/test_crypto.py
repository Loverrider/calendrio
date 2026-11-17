import io
import os

import pytest

from conftest import MASTER_KEY, ingest, make_client, upload, wait_job, layer
from fdt_api import crypto
from fdt_api.crypto import DataKey, EncryptWriter, IntegrityError, decrypt_bytes, decrypt_chunks, encrypt_bytes

API = "/api/v1"
CS = 1 << crypto.DEFAULT_CHUNK_LOG2


def enc(dk, data, log2=10):
    b = io.BytesIO()
    w = EncryptWriter(b, dk, chunk_log2=log2)
    w.write(data)
    w.close()
    return b.getvalue()


@pytest.mark.parametrize("n", [0, 1, 1023, 1024, 1025, 5000, 10 * 1024])
def test_roundtrip_sizes_and_plaintext_size(n, tmp_path):
    dk = DataKey.new()
    data = os.urandom(n)
    blob = enc(dk, data)
    assert b"".join(decrypt_chunks(io.BytesIO(blob), dk)) == data
    p = tmp_path / "f.enc"
    p.write_bytes(blob)
    assert crypto.plaintext_size(p) == n


def test_streaming_writes_in_odd_pieces():
    dk = DataKey.new()
    data = os.urandom(5000)
    b = io.BytesIO()
    w = EncryptWriter(b, dk, chunk_log2=10)
    for i in range(0, len(data), 333):
        w.write(data[i:i + 333])
    w.close()
    assert decrypt_bytes(dk, b.getvalue()) == data


def test_default_chunking_multi_chunk():
    dk = DataKey.new()
    data = os.urandom(2 * CS + 17)
    blob = encrypt_bytes(dk, data)
    assert len(blob) == crypto.HEADER_LEN + len(data) + 3 * crypto.TAG
    assert decrypt_bytes(dk, blob) == data


def test_no_plaintext_in_ciphertext_and_unique_per_file():
    dk = DataKey.new()
    data = b"PATIENT-SECRET" * 100
    a, b = enc(dk, data), enc(dk, data)
    assert b"PATIENT-SECRET" not in a and a != b  # per-file salt/key


def test_bit_flip_detected():
    dk = DataKey.new()
    blob = bytearray(enc(dk, os.urandom(5000)))
    blob[crypto.HEADER_LEN + 100] ^= 1
    with pytest.raises(IntegrityError):
        decrypt_bytes(dk, bytes(blob))


def test_header_tamper_detected():
    dk = DataKey.new()
    blob = bytearray(enc(dk, os.urandom(3000)))
    blob[6] ^= 1  # chunk-size field: header is bound into every chunk's AAD (or rejected as malformed)
    with pytest.raises(IntegrityError):
        decrypt_bytes(dk, bytes(blob))
    blob = bytearray(enc(dk, os.urandom(3000)))
    blob[20] ^= 1  # salt -> different file key
    with pytest.raises(IntegrityError):
        decrypt_bytes(dk, bytes(blob))


def test_truncation_at_chunk_boundary_detected():
    dk = DataKey.new()
    blob = enc(dk, os.urandom(4096 + 100))  # 4 full chunks of 1024 + final partial
    block = 1024 + crypto.TAG
    assert len(blob) == crypto.HEADER_LEN + 4 * block + 100 + crypto.TAG
    for keep in (1, 2, 3, 4):  # drop the final chunk (and more): cut exactly on chunk boundaries
        with pytest.raises(IntegrityError):
            decrypt_bytes(dk, blob[: crypto.HEADER_LEN + keep * block])
    with pytest.raises(IntegrityError):
        decrypt_bytes(dk, blob[:-1])  # mid-chunk truncation
    with pytest.raises(IntegrityError):
        decrypt_bytes(dk, blob[: crypto.HEADER_LEN])  # header only


def test_chunk_reordering_and_duplication_detected():
    dk = DataKey.new()
    blob = enc(dk, os.urandom(4 * 1024 + 5))
    block = 1024 + crypto.TAG
    h = blob[: crypto.HEADER_LEN]
    chunks = [blob[crypto.HEADER_LEN + i * block: crypto.HEADER_LEN + (i + 1) * block] for i in range(4)]
    tail = blob[crypto.HEADER_LEN + 4 * block:]
    swapped = h + chunks[1] + chunks[0] + chunks[2] + chunks[3] + tail
    with pytest.raises(IntegrityError):
        decrypt_bytes(dk, swapped)
    duplicated = h + chunks[0] + chunks[1] + chunks[1] + chunks[2] + chunks[3] + tail
    with pytest.raises(IntegrityError):
        decrypt_bytes(dk, duplicated)


def test_appended_chunk_detected():
    dk = DataKey.new()
    blob = enc(dk, os.urandom(2048 + 10))
    other = enc(dk, os.urandom(2048 + 10))
    with pytest.raises(IntegrityError):
        decrypt_bytes(dk, blob + other[crypto.HEADER_LEN: crypto.HEADER_LEN + 1024 + crypto.TAG])


def test_wrong_data_key_and_bad_magic():
    dk, other = DataKey.new(), DataKey.new()
    blob = enc(dk, b"x" * 100)
    with pytest.raises(IntegrityError):
        decrypt_bytes(other, blob)
    with pytest.raises(IntegrityError):
        decrypt_bytes(dk, b"NOPE" + blob[4:])


def test_key_wrap_binds_study_and_master():
    master = os.urandom(32)
    dk = DataKey.new()
    blob, kid = crypto.wrap_key(master, dk, "study-a")
    assert crypto.unwrap_key(master, blob, "study-a", kid).key == dk.key
    with pytest.raises(IntegrityError):
        crypto.unwrap_key(master, blob, "study-b", kid)  # wrapped key of one study cannot be moved to another
    with pytest.raises(IntegrityError):
        crypto.unwrap_key(os.urandom(32), blob, "study-a", kid)
    bad = bytearray(blob)
    bad[-1] ^= 1
    with pytest.raises(IntegrityError):
        crypto.unwrap_key(master, bytes(bad), "study-a", kid)


# ---------------------------------------------------------------- at the API / disk level
def _enc_files(study_dir):
    return [p for p in study_dir.rglob("*") if p.is_file()]


def test_everything_on_disk_is_ciphertext_and_scratch_is_clean(tmp_path, phantom_files):
    c = make_client(tmp_path)
    sid, job = ingest(c, [phantom_files["nifti"]])
    assert job["status"] == "succeeded"
    r = c.get(f"{API}/studies/{sid}/procedures/genioplasty/defaults")
    assert r.json()["available"]
    files = _enc_files(tmp_path / "data" / "studies" / sid)
    assert files
    for p in files:
        assert p.name.endswith(".enc"), p  # originals, study.json, manifest, layers, labels, job logs: all encrypted
        assert p.read_bytes()[:4] == b"FDTE", p
        assert (p.stat().st_mode & 0o077) == 0, f"{p} must not be group/world accessible"
    assert any("/logs/" in str(p) for p in files)  # job logs are among them
    # no plaintext anywhere under the data dir
    needle = (phantom_files["nifti"].read_bytes())[:200]
    for p in (tmp_path / "data").rglob("*"):
        if p.is_file() and p.suffix not in (".sqlite3", ".enc") and "sqlite" not in p.name:
            assert needle not in p.read_bytes()
    assert list((tmp_path / "data" / "scratch").iterdir()) == []  # per-job / per-request plaintext dirs are removed
    assert oct((tmp_path / "data" / "studies" / sid).stat().st_mode & 0o777) == "0o700"


def test_tampered_ciphertext_is_refused_by_the_api(tmp_path, phantom_files):
    c = make_client(tmp_path)
    sid, job = ingest(c, [phantom_files["nifti"]])
    m = c.get(f"{API}/studies/{sid}").json()
    skin = layer(m, "skin")
    assert c.get(f"{API}/studies/{sid}/layers/{skin['id']}/mesh").status_code == 200
    p = tmp_path / "data" / "studies" / sid / "layers" / f"{skin['id']}.glb.enc"
    os.chmod(p, 0o600)
    blob = bytearray(p.read_bytes())
    blob[len(blob) // 2] ^= 0xFF  # flip a byte in the middle: not the first chunk
    p.write_bytes(bytes(blob))
    r = c.get(f"{API}/studies/{sid}/layers/{skin['id']}/mesh")
    assert r.status_code == 500 and "integrity" in r.json()["detail"]
    assert any(a["action"] == "integrity_failure" for a in c.app.state.audit.records())
    # truncated manifest
    mp = tmp_path / "data" / "studies" / sid / "manifest.json.enc"
    os.chmod(mp, 0o600)
    mp.write_bytes(mp.read_bytes()[:-40])
    assert c.get(f"{API}/studies/{sid}").status_code == 500


def test_original_integrity_is_verified_when_processed(tmp_path, phantom_files):
    """Ciphertext authenticates, but the PLAINTEXT sha256 recorded at upload is also verified before processing."""
    c = make_client(tmp_path)
    r = upload(c, [phantom_files["nifti"]])
    sid, jid = r.json()["study_id"], r.json()["job_id"]
    assert wait_job(c, jid)["status"] == "succeeded"
    store = c.app.state.store
    rec = store.study_meta(sid)["originals"][0]
    # an attacker with the key store cannot do this, but a bug/operator could: valid ciphertext of DIFFERENT content
    p = store.phys(sid, rec["file"])
    os.chmod(p, 0o600)
    store.put_bytes(sid, rec["file"], b"substituted original")
    jid2 = c.app.state.jobs.submit("ingestion", study_id=sid, owner_id=c.app.state.auth.user_by_name("clin")["id"])
    c.app.state.supervisor.ensure_started()
    j = wait_job(c, jid2)
    assert j["status"] == "failed" and "sha256" in j["error"]
