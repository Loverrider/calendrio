"""Minimal VTK XML PolyData (.vtp) reader (meshio has none).

Supports inline DataArrays with format ascii, binary (base64, uncompressed) and binary with zlib compression.
``appended`` data and other compressors (lz4/lzma/zstd) raise a clear error."""
from __future__ import annotations

import base64
import struct
import zlib
import xml.etree.ElementTree as ET

import numpy as np

_DT = {"Float32": "f4", "Float64": "f8", "Int8": "i1", "UInt8": "u1", "Int16": "i2", "UInt16": "u2",
       "Int32": "i4", "UInt32": "u4", "Int64": "i8", "UInt64": "u8"}


def _decode(da: ET.Element, header_type: str, compressor: str | None, byteorder: str) -> np.ndarray:
    dt = np.dtype(_DT[da.get("type")]).newbyteorder(byteorder)
    fmt = da.get("format", "ascii")
    ncomp = int(da.get("NumberOfComponents", "1"))
    text = (da.text or "").strip()
    if fmt == "ascii":
        arr = np.array(text.split(), dtype=np.float64 if dt.kind == "f" else np.int64).astype(dt)
    elif fmt == "binary":
        hs = 8 if header_type == "UInt64" else 4
        hdt = "<u8" if hs == 8 else "<u4"
        hdt = np.dtype(hdt).newbyteorder(byteorder)
        if compressor is None:
            raw = base64.b64decode(text)
            n = int(np.frombuffer(raw[:hs], dtype=hdt)[0])
            data = raw[hs:hs + n]
        elif compressor.endswith("ZLibDataCompressor"):
            first = base64.b64decode(text[: 4 * hs])
            nblocks = int(np.frombuffer(first[:hs], dtype=hdt)[0])
            hbytes = (3 + nblocks) * hs
            hchars = ((hbytes + 2) // 3) * 4
            hdr = np.frombuffer(base64.b64decode(text[:hchars]), dtype=hdt)
            sizes = hdr[3:3 + nblocks]
            payload = base64.b64decode(text[hchars:])
            data, pos = b"", 0
            for s in sizes:
                data += zlib.decompress(payload[pos:pos + int(s)])
                pos += int(s)
        else:
            raise ValueError(f"unsupported VTK compressor {compressor}")
        arr = np.frombuffer(data, dtype=dt).copy()
    else:
        raise ValueError(f"VTK DataArray format '{fmt}' (e.g. appended data) is not supported")
    return arr.reshape(-1, ncomp) if ncomp > 1 else arr


def read_vtp(path):
    """Returns (points, faces|None, tets=None, point_data, cell_data, skipped_types)."""
    root = ET.parse(str(path)).getroot()
    if root.tag != "VTKFile" or root.get("type") != "PolyData":
        raise ValueError("not a VTK PolyData file")
    ht = root.get("header_type", "UInt32")
    comp = root.get("compressor")
    bo = "<" if root.get("byte_order", "LittleEndian") == "LittleEndian" else ">"
    pieces = root.findall("./PolyData/Piece")
    if len(pieces) != 1:
        raise ValueError("only single-piece PolyData is supported")
    pc = pieces[0]
    pts = _decode(pc.find("./Points/DataArray"), ht, comp, bo).astype(np.float64).reshape(-1, 3)
    polys = {da.get("Name"): _decode(da, ht, comp, bo) for da in pc.findall("./Polys/DataArray")}
    conn, offs = polys.get("connectivity"), polys.get("offsets")
    tris, skipped = [], set()
    if conn is not None and offs is not None:
        start = 0
        for end in offs:
            poly = conn[start:end]
            start = end
            if len(poly) == 3:
                tris.append(poly)
            elif len(poly) == 4:
                tris.append(poly[[0, 1, 2]])
                tris.append(poly[[0, 2, 3]])
                skipped.add("quad (triangulated)")
            else:
                skipped.add(f"polygon{len(poly)}")
    faces = np.array(tris, dtype=np.int64) if tris else None
    pdata = {da.get("Name"): _decode(da, ht, comp, bo) for da in pc.findall("./PointData/DataArray")}
    return pts, faces, None, pdata, {}, skipped
