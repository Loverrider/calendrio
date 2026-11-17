"""Content sniffing first (magic bytes), file extension second."""
from __future__ import annotations

import gzip
import hashlib
import struct
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


GIPL_MAGICS = (719555000, 4026526128)  # big-endian uint32 at byte offset 252 (ITK GIPL: current / legacy magic)


def _is_gipl_header(buf: bytes) -> bool:
    return len(buf) >= 256 and struct.unpack(">I", buf[252:256])[0] in GIPL_MAGICS


_EXT = {
    ".dcm": "dicom", ".dicom": "dicom", ".nii": "nifti", ".nrrd": "nrrd", ".nhdr": "nrrd", ".mha": "mha", ".gipl": "gipl",
    ".mhd": "mha", ".stl": "stl", ".ply": "ply", ".obj": "obj", ".glb": "glb", ".gltf": "gltf",
    ".vtk": "vtk", ".vtu": "vtu", ".vtp": "vtp", ".msh": "msh", ".json": "json", ".zip": "zip",
    ".tar": "tar", ".tgz": "tar", ".raw": "raw-companion", ".zraw": "raw-companion",
}


def sniff(path: Path) -> str:
    """Return a format key or 'unknown'. Never raises."""
    name = path.name.lower()
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            head = f.read(2048)
    except OSError:
        return "unreadable"
    ext = Path(name).suffix
    if len(head) >= 132 and head[128:132] == b"DICM":
        return "dicom"
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
        return "zip"
    if head[:2] == b"\x1f\x8b":
        try:
            with gzip.open(path) as g:
                inner = g.read(1024)
        except Exception:
            if name.endswith((".tar.gz", ".tgz")):
                return "tar"
            if name.endswith(".nii.gz"):
                return "nifti"
            return "gzip-corrupt"
        if inner[257:262] == b"ustar":
            return "tar"
        if len(inner) >= 348 and inner[344:347] in (b"n+1", b"ni1"):
            return "nifti"
        if inner[:7] == b"NRRD000":
            return "nrrd"
        if _is_gipl_header(inner):
            return "gipl"
        return "gzip-unknown"
    if _is_gipl_header(head) and (ext == ".gipl" or len(head) >= 256):
        return "gipl"
    if head[:4] == b"glTF":
        return "glb"
    if head[:7] == b"NRRD000":
        return "nrrd"
    if len(head) >= 348 and head[344:347] in (b"n+1", b"ni1"):
        return "nifti"
    if head[257:262] == b"ustar":
        return "tar"
    if size >= 84 and len(head) >= 84:
        n = struct.unpack("<I", head[80:84])[0]
        if n > 0 and size == 84 + 50 * n:
            return "stl"
    text = head.lstrip()
    if text[:5] == b"solid" and b"facet" in head:
        return "stl"
    if text[:3] == b"ply":
        return "ply"
    if head[:14] == b"# vtk DataFile":
        return "vtk"
    if b"<VTKFile" in head[:600]:
        return "vtp" if b"PolyData" in head[:600] else "vtu"
    if head[:11] == b"$MeshFormat":
        return "msh"
    if text[:10] == b"ObjectType" or text[:5] == b"NDims" or b"ElementDataFile" in head:
        return "mha"
    if text[:1] in (b"{", b"[") and ext in (".json", ".gltf"):
        if ext == ".gltf" and b'"asset"' in head:
            return "gltf"
        return "json"
    if ext == ".obj":
        return "obj"
    if ext == ".dcm" or ext == ".dicom":
        return "dicom-nopreamble"
    if name.endswith(".nii.gz"):
        return "nifti"
    if name.endswith(".tar.gz"):
        return "tar"
    if ext in _EXT:
        return _EXT[ext]
    return "unknown"
