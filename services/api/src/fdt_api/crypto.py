"""Envelope encryption.

* Master key (32 bytes, ``FDT_MASTER_KEY`` / ``FDT_MASTER_KEY_FILE``) wraps a random 256-bit **data key per study**
  with AES-256-GCM (wrapped blob stored in the DB, AAD binds study id + master key id).
* Files: chunked streaming AES-256-GCM ("FDTE" v1).

  header (32 bytes) = magic ``FDTE`` | version(1) | algorithm(1)=1 | chunk_size_log2(1) | flags(1) |
                      data-key id (8) | file salt (16)
  per-file key      = HKDF-SHA256(data_key, salt = file salt, info = ``fdt-file-v1``)   (unique key per file, so the
                      12-byte nonce can simply be the chunk counter: no nonce can ever repeat under one key)
  chunk i           = AES-GCM(file_key, nonce = i as 12 bytes BE, plaintext chunk, AAD = header | i (8 BE) | final(1))
  The LAST chunk (possibly empty) carries final=1 in its AAD. Hence: reordering/duplicating chunks changes the
  counter -> tag failure; truncation (even on a chunk boundary) removes the final chunk -> tag failure;
  appending chunks makes the old final chunk "non-final" -> tag failure; header edits change every AAD.
"""
from __future__ import annotations

import base64
import hashlib
import os
import struct
from dataclasses import dataclass
from typing import BinaryIO, Iterable, Iterator, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"FDTE"
VERSION = 1
ALG_AES256GCM = 1
HEADER_LEN = 32
TAG = 16
DEFAULT_CHUNK_LOG2 = 20  # 1 MiB
_HDR = struct.Struct(">4sBBBB8s16s")


class IntegrityError(Exception):
    """Ciphertext failed authentication (tampered, truncated, reordered, wrong key) or is malformed."""


def master_kid(master: bytes) -> str:
    return hashlib.sha256(b"fdt-master-kid-v1" + master).hexdigest()[:16]


def generate_master_key_b64() -> str:
    return base64.b64encode(os.urandom(32)).decode()


@dataclass(frozen=True)
class DataKey:
    key: bytes
    kid: bytes  # 8 bytes, written into every file header

    @staticmethod
    def new() -> "DataKey":
        return DataKey(os.urandom(32), os.urandom(8))


def wrap_key(master: bytes, dk: DataKey, study_id: str) -> tuple[bytes, str]:
    kid = master_kid(master)
    nonce = os.urandom(12)
    aad = b"fdt-wrap-v1|" + study_id.encode() + b"|" + kid.encode()
    blob = nonce + AESGCM(master).encrypt(nonce, dk.kid + dk.key, aad)
    return blob, kid


def unwrap_key(master: bytes, blob: bytes, study_id: str, kid: str) -> DataKey:
    aad = b"fdt-wrap-v1|" + study_id.encode() + b"|" + kid.encode()
    try:
        raw = AESGCM(master).decrypt(bytes(blob[:12]), bytes(blob[12:]), aad)
    except InvalidTag:
        raise IntegrityError("cannot unwrap the study data key: wrong master key or tampered key record") from None
    return DataKey(raw[8:], raw[:8])


def _file_key(dk: DataKey, salt: bytes) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=b"fdt-file-v1").derive(dk.key)


def _aad(header: bytes, counter: int, final: bool) -> bytes:
    return header + counter.to_bytes(8, "big") + (b"\x01" if final else b"\x00")


class EncryptWriter:
    """File-like writer producing an FDTE stream. Holds back one chunk so the last one can be marked final."""

    def __init__(self, fh: BinaryIO, dk: DataKey, chunk_log2: int = DEFAULT_CHUNK_LOG2):
        self._fh, self._cs = fh, 1 << chunk_log2
        salt = os.urandom(16)
        self._header = _HDR.pack(MAGIC, VERSION, ALG_AES256GCM, chunk_log2, 0, dk.kid, salt)
        self._aead = AESGCM(_file_key(dk, salt))
        self._buf = bytearray()
        self._i = 0
        self._closed = False
        fh.write(self._header)

    def _emit(self, data: bytes, final: bool) -> None:
        ct = self._aead.encrypt(self._i.to_bytes(12, "big"), data, _aad(self._header, self._i, final))
        self._fh.write(ct)
        self._i += 1

    def write(self, data: bytes) -> int:
        if self._closed:
            raise ValueError("write to closed EncryptWriter")
        self._buf += data
        while len(self._buf) > self._cs:
            self._emit(bytes(self._buf[: self._cs]), False)
            del self._buf[: self._cs]
        return len(data)

    def close(self) -> None:
        if self._closed:
            return
        self._emit(bytes(self._buf), True)
        self._buf.clear()
        self._closed = True

    def __enter__(self) -> "EncryptWriter":
        return self

    def __exit__(self, et, ev, tb) -> None:
        if et is None:
            self.close()


def read_header(fh: BinaryIO) -> tuple[bytes, int, bytes, bytes]:
    h = fh.read(HEADER_LEN)
    if len(h) != HEADER_LEN:
        raise IntegrityError("encrypted file is truncated (header)")
    magic, ver, alg, clog2, _flags, kid, salt = _HDR.unpack(h)
    if magic != MAGIC or ver != VERSION or alg != ALG_AES256GCM or not (10 <= clog2 <= 26):
        raise IntegrityError("not an FDTE v1 file (bad magic/version/algorithm)")
    return h, clog2, kid, salt


def decrypt_chunks(fh: BinaryIO, dk: DataKey) -> Iterator[bytes]:
    """Yield plaintext chunks, authenticating each one before it is yielded."""
    header, clog2, kid, salt = read_header(fh)
    if kid != dk.kid:
        raise IntegrityError("file was encrypted under a different data key")
    aead = AESGCM(_file_key(dk, salt))
    block = (1 << clog2) + TAG
    cur = fh.read(block)
    i = 0
    if not cur:
        raise IntegrityError("encrypted file is truncated (no chunks)")
    while True:
        nxt = fh.read(block)
        final = not nxt
        if len(cur) < TAG:
            raise IntegrityError("encrypted file is truncated (partial chunk)")
        try:
            yield aead.decrypt(i.to_bytes(12, "big"), cur, _aad(header, i, final))
        except InvalidTag:
            raise IntegrityError(f"authentication failed at chunk {i}: file was modified, truncated or reordered") from None
        if final:
            return
        cur, i = nxt, i + 1


def plaintext_size(path: str | os.PathLike) -> int:
    """Exact plaintext length from the ciphertext length (no decryption)."""
    with open(path, "rb") as f:
        _h, clog2, _k, _s = read_header(f)
    total = os.path.getsize(path) - HEADER_LEN
    block = (1 << clog2) + TAG
    n = max(1, -(-total // block))
    return total - TAG * n


def is_fdte(path: str | os.PathLike) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) == MAGIC
    except OSError:
        return False


def encrypt_bytes(dk: DataKey, data: bytes) -> bytes:
    import io
    b = io.BytesIO()
    w = EncryptWriter(b, dk)
    w.write(data)
    w.close()
    return b.getvalue()


def decrypt_bytes(dk: DataKey, blob: bytes) -> bytes:
    import io
    return b"".join(decrypt_chunks(io.BytesIO(blob), dk))


def verify_file(path: str | os.PathLike, dk: DataKey) -> None:
    with open(path, "rb") as f:
        for _ in decrypt_chunks(f, dk):
            pass


def iter_file_chunks(path: str | os.PathLike, dk: Optional[DataKey], block: int = 1 << 20) -> Iterable[bytes]:
    """Plaintext chunks of a stored file (encrypted when ``dk`` is given, raw otherwise)."""
    with open(path, "rb") as f:
        if dk is None:
            while True:
                b = f.read(block)
                if not b:
                    return
                yield b
        else:
            yield from decrypt_chunks(f, dk)
