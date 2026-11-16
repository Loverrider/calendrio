"""Streaming multipart upload to disk (never holds a whole file in memory) with a hard size cap."""
from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path

from fastapi import HTTPException, Request
try:
    from python_multipart.multipart import MultipartParser, parse_options_header
except ImportError:  # older python-multipart
    from multipart.multipart import MultipartParser, parse_options_header
from starlette.concurrency import run_in_threadpool

from .store import flat_name, sanitize_relpath


class _Part:
    def __init__(self, tmp: Path, rel: str):
        self.tmp, self.rel = tmp, rel
        self.fh = open(tmp, "wb")
        self.h = hashlib.sha256()
        self.size = 0


async def receive_files(request: Request, originals: Path, max_bytes: int) -> tuple[list[dict], dict]:
    """Stream ``files`` parts into ``originals``. Returns (records, {flat_name: relpath}).

    Records: ``{"sha256", "size", "relpath", "path"}``. Files are renamed ``<sha256>_<flatname>`` and chmod 0444.
    Raises HTTPException 413 (cap exceeded) / 400 / 415."""
    ctype = request.headers.get("content-type", "")
    main, opts = parse_options_header(ctype)
    if main != b"multipart/form-data" or b"boundary" not in opts:
        raise HTTPException(415, "expected multipart/form-data with repeated field 'files'")
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > max_bytes + 1_000_000:
        raise HTTPException(413, f"upload exceeds the limit of {max_bytes // (1 << 20)} MB (FDT_MAX_UPLOAD_MB)")
    originals.mkdir(parents=True, exist_ok=True)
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
            st["cur"] = _Part(originals / f".incoming-{uuid.uuid4().hex}", rel)
            parts.append(st["cur"])

    def on_part_data(data, start, end):
        cur = st["cur"]
        if cur is not None:
            chunk = data[start:end]
            cur.fh.write(chunk)
            cur.h.update(chunk)
            cur.size += len(chunk)

    def on_part_end():
        cur = st["cur"]
        if cur is not None:
            cur.fh.close()
            st["cur"] = None

    parser = MultipartParser(opts[b"boundary"], {
        "on_part_begin": on_part_begin, "on_header_field": on_header_field, "on_header_value": on_header_value,
        "on_header_end": on_header_end, "on_headers_finished": on_headers_finished, "on_part_data": on_part_data,
        "on_part_end": on_part_end})

    def cleanup():
        for p in parts:
            try:
                p.fh.close()
                if p.tmp.exists():
                    p.tmp.unlink()
            except OSError:
                pass

    total = 0
    try:
        async for chunk in request.stream():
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
    records, names = [], {}
    for p in parts:
        sha = p.h.hexdigest()
        flat = f"{sha}_{flat_name(p.rel)}"
        dest = originals / flat
        if dest.exists():  # identical bytes under the same name: keep the existing read-only original
            p.tmp.unlink()
        else:
            os.replace(p.tmp, dest)
            os.chmod(dest, 0o444)
        names[flat] = p.rel
        records.append({"sha256": sha, "size": p.size, "relpath": p.rel, "path": dest})
    return records, names
