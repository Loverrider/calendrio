"""Minimal GLB reader/writer.

The writer exists because the deformed-mesh contract needs custom vertex attributes (``_DISPLACEMENT``,
``_UNCERTAINTY``) and an *unchanged vertex order*, which trimesh does not promise. One buffer, one mesh, one
triangle primitive, indices uint32, POSITION with the required min/max.
"""
from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Optional

import numpy as np

_COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}
_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def vertex_normals(vertices: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Area-weighted vertex normals (float32)."""
    v = np.asarray(vertices, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int64)
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])  # length = 2 * area
    n = np.zeros_like(v)
    for k in range(3):
        np.add.at(n, f[:, k], fn)
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, ln, out=np.zeros_like(n), where=ln > 1e-30)
    return n.astype(np.float32)


def _pad4(b: bytes, fill: bytes) -> bytes:
    return b + fill * ((-len(b)) % 4)


def write_glb(path: Path, vertices: np.ndarray, faces: np.ndarray, normals: Optional[np.ndarray] = None,
              extra: Optional[dict] = None) -> None:
    """Write a GLB. ``extra``: ``{"_DISPLACEMENT": (N,3), "_UNCERTAINTY": (N,)}`` custom float32 attributes."""
    data = glb_bytes(vertices, faces, normals, extra)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(path) + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def glb_bytes(vertices: np.ndarray, faces: np.ndarray, normals: Optional[np.ndarray] = None,
              extra: Optional[dict] = None) -> bytes:
    """GLB as bytes (the caller encrypts them: no plaintext file needs to exist)."""
    pos = np.ascontiguousarray(vertices, dtype="<f4")
    idx = np.ascontiguousarray(faces, dtype="<u4").reshape(-1, 3)
    n = len(pos)
    if n == 0 or len(idx) == 0:
        raise ValueError("cannot write an empty mesh")
    if idx.max() >= n:
        raise ValueError("face index out of range")
    if normals is None:
        normals = vertex_normals(pos, idx)
    attrs: dict[str, np.ndarray] = {"POSITION": pos, "NORMAL": np.ascontiguousarray(normals, dtype="<f4")}
    for k, v in (extra or {}).items():
        if not k.startswith("_"):
            raise ValueError("custom glTF attributes must start with an underscore")
        a = np.ascontiguousarray(v, dtype="<f4")
        if a.shape[0] != n:
            raise ValueError(f"{k}: expected {n} rows, got {a.shape[0]}")
        attrs[k] = a
    chunks: list[bytes] = []
    views, accessors = [], []
    offset = 0

    def add(arr: np.ndarray, atype: str, ctype: int, target: int, bounds: bool = False) -> int:
        nonlocal offset
        raw = _pad4(arr.tobytes(), b"\x00")
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": arr.nbytes, "target": target})
        acc = {"bufferView": len(views) - 1, "componentType": ctype, "count": int(arr.shape[0]), "type": atype}
        if bounds:
            acc["min"] = [float(x) for x in arr.min(axis=0)]
            acc["max"] = [float(x) for x in arr.max(axis=0)]
        accessors.append(acc)
        chunks.append(raw)
        offset += len(raw)
        return len(accessors) - 1

    attr_idx = {}
    for name, arr in attrs.items():
        atype = "SCALAR" if arr.ndim == 1 else ("VEC3" if arr.shape[1] == 3 else None)
        if atype is None:
            raise ValueError(f"{name}: unsupported shape {arr.shape}")
        attr_idx[name] = add(arr, atype, 5126, 34962, bounds=(name == "POSITION"))
    ind_idx = add(idx.reshape(-1), "SCALAR", 5125, 34963)
    doc = {
        "asset": {"version": "2.0", "generator": "fdt_api"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": attr_idx, "indices": ind_idx, "mode": 4}]}],
        "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": offset}],
    }
    js = _pad4(json.dumps(doc, separators=(",", ":")).encode(), b" ")
    binb = b"".join(chunks)
    total = 12 + 8 + len(js) + 8 + len(binb)
    return (struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(js), b"JSON") + js
            + struct.pack("<I4s", len(binb), b"BIN\x00") + binb)


def parse_glb(data: bytes) -> tuple[dict, bytes]:
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2:
        raise ValueError("not a GLB v2 file")
    off, doc, binb = 12, None, b""
    while off < min(length, len(data)):
        clen, ctype = struct.unpack_from("<I4s", data, off)
        body = data[off + 8: off + 8 + clen]
        if ctype == b"JSON":
            doc = json.loads(body.decode())
        elif ctype == b"BIN\x00":
            binb = bytes(body)
        off += 8 + clen
    if doc is None:
        raise ValueError("GLB has no JSON chunk")
    return doc, binb


def read_accessor(doc: dict, binb: bytes, index: int) -> np.ndarray:
    acc = doc["accessors"][index]
    if "sparse" in acc:
        raise ValueError("sparse accessors are not supported")
    bv = doc["bufferViews"][acc["bufferView"]]
    dt = np.dtype(_COMP[acc["componentType"]]).newbyteorder("<")
    nc = _NCOMP[acc["type"]]
    start = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = bv.get("byteStride")
    esize = dt.itemsize * nc
    if stride in (None, 0, esize):
        arr = np.frombuffer(binb, dtype=dt, count=acc["count"] * nc, offset=start)
    else:
        rows = [np.frombuffer(binb, dtype=dt, count=nc, offset=start + i * stride) for i in range(acc["count"])]
        arr = np.concatenate(rows) if rows else np.zeros(0, dt)
    arr = arr.reshape(acc["count"], nc) if nc > 1 else arr.reshape(acc["count"])
    return np.array(arr)


def read_glb_mesh(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """(vertices float32 (N,3), faces int64 (M,3)) of the first primitive, order preserved."""
    return read_glb_mesh_bytes(Path(path).read_bytes())


def read_glb_mesh_bytes(data: bytes) -> tuple[np.ndarray, np.ndarray]:
    doc, binb = parse_glb(data)
    prim = doc["meshes"][0]["primitives"][0]
    verts = read_accessor(doc, binb, prim["attributes"]["POSITION"]).astype(np.float32)
    faces = read_accessor(doc, binb, prim["indices"]).astype(np.int64).reshape(-1, 3)
    return verts, faces


def read_glb_attributes(path: Path) -> dict[str, np.ndarray]:
    return read_glb_attributes_bytes(Path(path).read_bytes())


def read_glb_attributes_bytes(data: bytes) -> dict[str, np.ndarray]:
    doc, binb = parse_glb(data)
    prim = doc["meshes"][0]["primitives"][0]
    out = {k: read_accessor(doc, binb, i) for k, i in prim["attributes"].items()}
    out["indices"] = read_accessor(doc, binb, prim["indices"]).astype(np.int64).reshape(-1, 3)
    return out
