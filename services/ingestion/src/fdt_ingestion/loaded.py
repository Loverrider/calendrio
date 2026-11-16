"""Data classes shared between ingestion and downstream packages (docs/ARCHITECTURE.md section 4)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np
from fdt_schema import QCIssue, Severity, SourceRecord


@dataclass
class LoadedVolume:
    """Voxel grid in canonical LPS mm. ``array`` is indexed [z, y, x];
    ``spacing``/``origin`` are (x, y, z) mm; ``direction`` is the ITK 3x3 matrix (columns = axis directions)."""

    array: np.ndarray
    spacing: tuple[float, float, float]
    origin: tuple[float, float, float]
    direction: np.ndarray
    is_label: bool = False
    label_names: Optional[dict[int, str]] = None
    label_info: dict[int, dict[str, Any]] = field(default_factory=dict)  # sidecar info per label id
    modality: Optional[str] = None
    source_id: Optional[str] = None


@dataclass
class LoadedMesh:
    """Mesh in its native frame/unit (except that a *declared* unit is converted to mm at load time).

    ``cell_data`` is nested: ``{"triangle": {name: array}, "tetra": {name: array}}``."""

    vertices: np.ndarray
    faces: Optional[np.ndarray] = None
    cells_tet: Optional[np.ndarray] = None
    point_data: dict[str, np.ndarray] = field(default_factory=dict)
    cell_data: dict[str, dict[str, np.ndarray]] = field(default_factory=dict)
    name: str = ""
    declared: dict[str, Any] = field(default_factory=dict)  # sidecar entry (structure, anatomical_class, ...)
    unit_scale_applied: float = 1.0  # factor applied at load time to reach mm (1.0 if none)
    source_id: Optional[str] = None


@dataclass
class IngestionResult:
    sources: list[SourceRecord] = field(default_factory=list)
    volumes: dict[str, LoadedVolume] = field(default_factory=dict)
    meshes: dict[str, LoadedMesh] = field(default_factory=dict)
    issues: list[QCIssue] = field(default_factory=list)
    sidecars: list[dict[str, Any]] = field(default_factory=list)
    workdir: Optional[Path] = None

    def source(self, source_id: str) -> SourceRecord:
        for s in self.sources:
            if s.id == source_id:
                return s
        raise KeyError(source_id)

    def add_issue(self, severity: str, code: str, message: str, source_id: Optional[str] = None) -> None:
        self.issues.append(QCIssue(severity=Severity(severity), code=code, message=message, source_id=source_id))
