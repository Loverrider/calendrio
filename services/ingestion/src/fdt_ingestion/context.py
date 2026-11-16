from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Optional

import numpy as np
from fdt_schema import SourceRecord, VolumeGeometry

from .loaded import IngestionResult, LoadedVolume


@dataclass
class Item:
    path: Path
    display: str  # name used for sidecar matching / reporting (relative within archive)
    archive_id: Optional[str] = None
    depth: int = 0

    @property
    def base(self) -> str:
        return PurePosixPath(self.display.replace("\\", "/")).name


def json_safe(o: Any) -> Any:
    """Convert numpy / odd types into JSON-safe python."""
    return json.loads(json.dumps(o, default=_default))


def _default(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (bytes, bytearray)):
        return f"<{len(o)} bytes>"
    if isinstance(o, (set, tuple)):
        return list(o)
    return str(o)


def hash8(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:16]


LABEL_HINT = re.compile(r"(seg|label|mask)", re.I)


class Ctx:
    def __init__(self, workdir: Path):
        self.result = IngestionResult(workdir=workdir)
        self.workdir = workdir

    # ------------------------------------------------------------------ issues / sources
    def issue(self, severity, code, message, source_id=None):
        self.result.add_issue(severity, code, message, source_id)

    def add_source(self, **kw) -> SourceRecord:
        rec = SourceRecord(**kw)
        self.result.sources.append(rec)
        return rec

    # ------------------------------------------------------------------ sidecar
    def sidecar_lookup(self, section: str, display: str, geom: Optional[str] = None) -> Optional[dict]:
        disp = display.replace("\\", "/")
        base = PurePosixPath(disp).name
        for sc in self.result.sidecars:
            table = sc.get(section) or {}
            if not isinstance(table, dict):
                continue
            keys = []
            if geom:
                keys += [f"{disp}#{geom}", f"{base}#{geom}"]
            keys += [disp, base]
            for k in keys:
                if k in table and isinstance(table[k], dict):
                    return table[k]
            for k, v in table.items():  # allow sidecar keys with directories
                if isinstance(v, dict) and PurePosixPath(k.replace("\\", "/")).name == base and "#" not in k:
                    return v
        return None

    # ------------------------------------------------------------------ volumes
    def register_volume(self, *, filename: str, fmt: str, sha256: str, size_bytes: int, array: np.ndarray,
                        spacing, origin, direction, is_label: bool, modality: Optional[str],
                        metadata: dict, label_names=None, label_info=None, member_files=None,
                        warnings=None) -> str:
        spacing = tuple(float(s) for s in spacing)
        origin = tuple(float(s) for s in origin)
        d = np.asarray(direction, dtype=float).reshape(3, 3)
        ratio = float(max(spacing) / min(spacing)) if min(spacing) > 0 else float("inf")
        geom = VolumeGeometry(shape_zyx=[int(n) for n in array.shape], spacing_mm=list(spacing),
                              origin_mm=list(origin), direction=d.tolist(), anisotropy_ratio=ratio)
        rec = self.add_source(filename=filename, format=fmt, sha256=sha256, size_bytes=size_bytes,
                              modality=modality, kind="LABEL_VOLUME" if is_label else "VOLUME",
                              metadata=json_safe(metadata), geometry=geom, member_files=member_files or [],
                              warnings=list(warnings or []))
        self.result.volumes[rec.id] = LoadedVolume(
            array=array, spacing=spacing, origin=origin, direction=d, is_label=is_label,
            label_names=label_names, label_info=label_info or {}, modality=modality, source_id=rec.id)
        if ratio > 1.5:
            msg = f"voxel spacing {spacing} mm is anisotropic (max/min = {ratio:.2f})"
            rec.warnings.append(msg)
            self.issue("WARNING", "ANISOTROPIC_VOXELS", msg, rec.id)
        if np.abs(d.T @ d - np.eye(3)).max() > 1e-3:
            msg = "direction matrix is not orthonormal (shear / non-orthogonal axes); geometry may be approximate"
            rec.warnings.append(msg)
            self.issue("WARNING", "NON_ORTHOGONAL_DIRECTION", msg, rec.id)
        return rec.id
