"""Streaming multipart upload to disk (never holds a whole file in memory) with a hard size cap. Each file part is
encrypted on the fly (chunked AES-256-GCM) while its plaintext sha256 is computed; no plaintext ever touches the disk."""
from __future__ import annotations

import asyncio
import hashlib
import os
import time
import uuid

from fastapi import HTTPException, Request
try:
    from python_multipart.multipart import MultipartParser, parse_options_header
except ImportError:  # older python-multipart
    from multipart.multipart import MultipartParser, parse_options_header
from starlette.concurrency import run_in_threadpool

from .store import Store, sanitize_relpath


class _Part:
    def __init__(self, store: Store, study_id: str, rel: str):
        self.rel = rel
        self.logical = f"originals/orig-{uuid.uuid4().hex}"
        self.sink = store.open_sink(study_id, self.logical, mode=0o400)  # immutable once committed
        self.h = hashlib.sha256()
        self.size = 0
        self.done = False


async def receive_files(request: Request, store: Store, study_id: str, max_bytes: int,
                        timeout_s: float = 3600.0, idle_s: float = 60.0) -> list[dict]:
    """Stream ``files`` parts into ``studies/<id>/originals`` (encrypted, chmod 0400).

    Returns records ``{"file": logical path, "sha256": plaintext sha256, "size", "relpath": uploaded relative name}``.
    Raises HTTPException 413 (cap exceeded) / 400 / 408 (too slow) / 415."""
    ctype = request.headers.get("content-type", "")
    main, opts = parse_options_header(ctype)
    if main != b"multipart/form-data" or b"boundary" not in opts:
        raise HTTPException(415, "expected multipart/form-data with repeated field 'files'")
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > max_bytes + 1_000_000:
        raise HTTPException(413, f"upload exceeds the limit of {max_bytes // (1 << 20)} MB (FDT_MAX_UPLOAD_MB)")
    parts: list[_Part] = []
    st: dict = {"cur": None, "hf": b"", "hv": b"", "headers": {}}

    def on_part_begin():
        st.update(cur=None, hf=b"", hv=b"", headers={})

    def on_header_field(data, start, end):
        st["hf"] += data[start:end]

    def on_header_value(data, start, end):
        st["hv"] += data[start:end]

    def on_header_end():
        st["headers"][st["hf"].lower()] = st["hv"]
        st["hf"], st["hv"] = b"", b""

    def on_headers_finished():
        cd = st["headers"].get(b"content-disposition", b"")
        _v, p = parse_options_header(cd)
        if p.get(b"name") == b"files" and b"filename" in p:
            rel = sanitize_relpath(p[b"filename"].decode("utf-8", "replace"))
            st["cur"] = _Part(store, study_id, rel)
            parts.append(st["cur"])

    def on_part_data(data, start, end):
        cur = st["cur"]
        if cur is not None:
            chunk = data[start:end]
            cur.sink.write(chunk)
            cur.h.update(chunk)
            cur.size += len(chunk)

    def on_part_end():
        cur = st["cur"]
        if cur is not None:
            cur.sink.commit()  # finalises the last (final-flagged) encrypted chunk, fsync, chmod 0400, atomic rename
            cur.done = True
            st["cur"] = None

    parser = MultipartParser(opts[b"boundary"], {
        "on_part_begin": on_part_begin, "on_header_field": on_header_field, "on_header_value": on_header_value,
        "on_header_end": on_header_end, "on_headers_finished": on_headers_finished, "on_part_data": on_part_data,
        "on_part_end": on_part_end})

    def cleanup():
        for p in parts:
            try:
                if p.done:
                    store.remove_file(study_id, p.logical)
                else:
                    p.sink.abort()
            except OSError:
                pass

    total = 0
    t0 = time.monotonic()
    try:
        it = request.stream().__aiter__()
        while True:
            try:
                chunk = await asyncio.wait_for(it.__anext__(), timeout=idle_s)
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError:
                raise HTTPException(408, f"upload stalled: no data received for {idle_s:g} s") from None
            if time.monotonic() - t0 > timeout_s:
                raise HTTPException(408, f"upload exceeded the time limit of {timeout_s:g} s (FDT_UPLOAD_TIMEOUT_S)")
            total += len(chunk)
            if total > max_bytes + 1_000_000:
                raise HTTPException(413, f"upload exceeds the limit of {max_bytes // (1 << 20)} MB (FDT_MAX_UPLOAD_MB)")
            await run_in_threadpool(parser.write, chunk)
            if sum(p.size for p in parts) > max_bytes:
                raise HTTPException(413, f"upload exceeds the limit of {max_bytes // (1 << 20)} MB (FDT_MAX_UPLOAD_MB)")
        parser.finalize()
    except HTTPException:
        cleanup()
        raise
    except Exception as e:
        cleanup()
        raise HTTPException(400, f"malformed multipart body: {type(e).__name__}") from e
    if not parts:
        raise HTTPException(400, "no files were uploaded (multipart field 'files', repeated)")
    return [{"file": p.logical, "sha256": p.h.hexdigest(), "size": p.size, "relpath": p.rel} for p in parts]
