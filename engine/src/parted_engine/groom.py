"""groom.bin reader/writer, layout in schema/README.md (little-endian, no padding)."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MAGIC = b"PGRM"
VERSION = 1
_HEADER = struct.Struct("<4sIIII")  # magic, version, curve_count, point_count, flags


class GroomError(ValueError):
    pass


@dataclass
class Groom:
    counts: np.ndarray  # u32 [C] points per curve
    positions: np.ndarray  # f32 [P, 3] scene units/axes
    radius: np.ndarray  # f32 [P]
    root_uv: np.ndarray  # f32 [C, 2]
    seed: np.ndarray  # u32 [C]

    @property
    def curve_count(self) -> int:
        return int(self.counts.shape[0])

    @property
    def point_count(self) -> int:
        return int(self.positions.shape[0])


def expected_size(curve_count: int, point_count: int) -> int:
    return 20 + 16 * curve_count + 16 * point_count


def read_header(data: bytes) -> tuple[int, int]:
    """Return (curve_count, point_count) after checking magic, version, flags."""
    if len(data) < _HEADER.size:
        raise GroomError(f"groom.bin too short for a header ({len(data)} bytes)")
    magic, version, c, p, flags = _HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise GroomError(f"bad magic {magic!r}, expected {MAGIC!r}")
    if version != VERSION:
        raise GroomError(f"unsupported groom.bin version {version}")
    if flags != 0:
        raise GroomError(f"reserved flags must be 0, got {flags}")
    return c, p


def decode_groom(data: bytes) -> Groom:
    c, p = read_header(data)
    if len(data) != expected_size(c, p):
        raise GroomError(f"groom.bin size {len(data)} != expected {expected_size(c, p)} for C={c}, P={p}")
    off = _HEADER.size

    def take(dtype: str, n: int) -> np.ndarray:
        nonlocal off
        arr = np.frombuffer(data, dtype=dtype, count=n, offset=off).copy()
        off += arr.nbytes
        return arr

    counts = take("<u4", c)
    if c and int(counts.min()) < 2:
        raise GroomError("every curve needs at least 2 points")
    if int(counts.sum(dtype=np.uint64)) != p:
        raise GroomError(f"sum of points per curve ({int(counts.sum(dtype=np.uint64))}) != point_count {p}")
    positions = take("<f4", 3 * p).reshape(p, 3)
    radius = take("<f4", p)
    root_uv = take("<f4", 2 * c).reshape(c, 2)
    seed = take("<u4", c)
    for name, arr in (("positions", positions), ("radius", radius), ("root_uv", root_uv)):
        if not np.all(np.isfinite(arr)):
            raise GroomError(f"non-finite values in {name}")
    if p and float(radius.min()) < 0.0:
        raise GroomError("negative radius")
    return Groom(counts, positions, radius, root_uv, seed)


def encode_groom(g: Groom) -> bytes:
    counts = np.ascontiguousarray(g.counts, dtype="<u4")
    positions = np.ascontiguousarray(g.positions, dtype="<f4").reshape(-1, 3)
    radius = np.ascontiguousarray(g.radius, dtype="<f4").reshape(-1)
    root_uv = np.ascontiguousarray(g.root_uv, dtype="<f4").reshape(-1, 2)
    seed = np.ascontiguousarray(g.seed, dtype="<u4")
    c, p = counts.shape[0], positions.shape[0]
    if radius.shape[0] != p or root_uv.shape[0] != c or seed.shape[0] != c:
        raise GroomError("inconsistent array lengths")
    if c and int(counts.min()) < 2:
        raise GroomError("every curve needs at least 2 points")
    if int(counts.sum(dtype=np.uint64)) != p:
        raise GroomError("sum of points per curve != point count")
    out = bytearray(_HEADER.pack(MAGIC, VERSION, c, p, 0))
    for arr in (counts, positions, radius, root_uv, seed):
        out += arr.tobytes()
    assert len(out) == expected_size(c, p)
    return bytes(out)


def read_groom(path: str | Path) -> Groom:
    return decode_groom(Path(path).read_bytes())


def write_groom(path: str | Path, g: Groom) -> None:
    Path(path).write_bytes(encode_groom(g))
