from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ENGINE_VERSION = "0.1.0"
SCHEMA_VERSION = "0.1"


def _uuid() -> str:
    return str(uuid.uuid4())


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=False)


class DataStatus(str, Enum):
    MEASURED = "MEASURED"
    SEGMENTED = "SEGMENTED"
    ESTIMATED = "ESTIMATED"
    MISSING = "MISSING"


class AnatomicalClass(str, Enum):
    SKELETAL = "SKELETAL"
    CARTILAGINOUS = "CARTILAGINOUS"
    MUSCULAR = "MUSCULAR"
    SOFT_TISSUE = "SOFT_TISSUE"
    OTHER = "OTHER"


class Representation(str, Enum):
    VOLUME = "VOLUME"
    LABEL_VOLUME = "LABEL_VOLUME"
    SURFACE_MESH = "SURFACE_MESH"
    TET_MESH = "TET_MESH"
    NONE = "NONE"


class AcquisitionMethod(str, Enum):
    CT = "CT"
    CBCT = "CBCT"
    MR = "MR"
    SURFACE_SCAN = "SURFACE_SCAN"
    SEGMENTATION_FILE = "SEGMENTATION_FILE"
    DERIVED = "DERIVED"
    UNKNOWN = "UNKNOWN"


class Severity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class SourceFormat(str, Enum):
    DICOM = "DICOM"
    DICOM_SEG = "DICOM_SEG"
    NIFTI = "NIFTI"
    NRRD = "NRRD"
    METAIMAGE = "METAIMAGE"
    GLTF = "GLTF"
    OBJ = "OBJ"
    PLY = "PLY"
    STL = "STL"
    VTK = "VTK"
    MSH = "MSH"
    JSON = "JSON"
    ARCHIVE = "ARCHIVE"


class SourceKind(str, Enum):
    VOLUME = "VOLUME"
    LABEL_VOLUME = "LABEL_VOLUME"
    SURFACE_MESH = "SURFACE_MESH"
    TET_MESH = "TET_MESH"
    METADATA = "METADATA"


# --------------------------------------------------------------------------- source


class VolumeGeometry(_Base):
    shape_zyx: list[int] = Field(min_length=3, max_length=3)
    spacing_mm: list[float] = Field(min_length=3, max_length=3)
    origin_mm: list[float] = Field(min_length=3, max_length=3)
    direction: list[list[float]]
    anisotropy_ratio: float = 1.0

    @field_validator("direction")
    @classmethod
    def _dir33(cls, v):
        if len(v) != 3 or any(len(r) != 3 for r in v):
            raise ValueError("direction must be 3x3")
        return v


class SourceRecord(_Base):
    id: str = Field(default_factory=_uuid)
    filename: str
    format: SourceFormat
    sha256: str
    size_bytes: int = Field(ge=0)
    modality: Optional[str] = None
    kind: SourceKind
    metadata: dict[str, Any] = Field(default_factory=dict)
    geometry: Optional[VolumeGeometry] = None
    frame_declared: Optional[Literal["LPS", "RAS"]] = None
    unit_declared: Optional[Literal["mm", "m", "cm"]] = None
    member_files: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    # True when the source is (or may be) synthetic / phantom data, NOT patient measurements. Conservative: a false
    # positive is acceptable, a miss is not. ``synthetic_evidence`` lists the short, PHI-free reasons.
    synthetic: bool = False
    synthetic_evidence: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- layer


class ProvenanceStep(_Base):
    step: str
    engine: str
    engine_version: str = ENGINE_VERSION
    params: dict[str, Any] = Field(default_factory=dict)
    input_sha256: list[str] = Field(default_factory=list)
    timestamp: str = Field(default_factory=utcnow_iso)


class GeometryStats(_Base):
    n_vertices: int = Field(ge=0)
    n_faces: int = Field(ge=0)
    bbox_min_mm: list[float] = Field(min_length=3, max_length=3)
    bbox_max_mm: list[float] = Field(min_length=3, max_length=3)
    surface_area_mm2: float = Field(ge=0)
    volume_mm3: Optional[float] = None
    watertight: bool = False


class Uncertainty(_Base):
    kind: str
    value_mm: Optional[float] = None
    basis: str


class BiomechanicalProperties(_Base):
    model: str
    params: dict[str, Any] = Field(default_factory=dict)
    basis: Literal["LITERATURE", "MEASURED"]
    reference: str = ""
    patient_specific: bool = False


_IDENTITY = [[1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]


class Layer(_Base):
    id: str = Field(default_factory=_uuid)
    name: str
    structure: str
    anatomical_class: AnatomicalClass
    data_status: DataStatus
    representation: Representation
    acquisition_method: AcquisitionMethod = AcquisitionMethod.UNKNOWN
    source_ids: list[str] = Field(default_factory=list)
    resolution_mm: Optional[list[float]] = None
    transform: list[list[float]] = Field(default_factory=lambda: [list(r) for r in _IDENTITY])
    provenance: list[ProvenanceStep] = Field(default_factory=list)
    biomechanical_properties: Optional[BiomechanicalProperties] = None
    uncertainty: Optional[Uncertainty] = None
    adjacent_layer_ids: list[str] = Field(default_factory=list)
    geometry_stats: Optional[GeometryStats] = None
    artifact: Optional[str] = None
    notes: list[str] = Field(default_factory=list)
    synthetic: bool = False  # derived (even partly) from synthetic / phantom input; see SourceRecord.synthetic

    @field_validator("transform")
    @classmethod
    def _t44(cls, v):
        if len(v) != 4 or any(len(r) != 4 for r in v):
            raise ValueError("transform must be 4x4")
        return v

    @field_validator("resolution_mm")
    @classmethod
    def _res(cls, v):
        if v is not None and len(v) != 3:
            raise ValueError("resolution_mm must have 3 entries")
        return v

    @model_validator(mode="after")
    def _consistency(self):
        if self.data_status == DataStatus.MISSING:
            if self.representation != Representation.NONE:
                raise ValueError("MISSING layer must have representation NONE")
            if self.artifact is not None:
                raise ValueError("MISSING layer must have artifact None")
        else:
            if not self.source_ids:
                raise ValueError("non-MISSING layer requires at least one source_id")
            if not self.provenance:
                raise ValueError("non-MISSING layer requires at least one provenance step")
        return self


# --------------------------------------------------------------------------- QC


class QCIssue(_Base):
    severity: Severity
    code: str
    message: str
    source_id: Optional[str] = None
    layer_id: Optional[str] = None


class QCReport(_Base):
    issues: list[QCIssue] = Field(default_factory=list)


# --------------------------------------------------------------------------- simulation


class GenioplastyPlan(_Base):
    plane_point_mm: list[float] = Field(min_length=3, max_length=3)
    plane_normal: list[float] = Field(min_length=3, max_length=3)
    translation_mm: list[float] = Field(min_length=3, max_length=3)
    rotation_deg: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0], min_length=3, max_length=3)
    roi_radius_mm: float = 40.0


class MaterialSummary(_Base):
    label: str
    model: str
    params: dict[str, Any] = Field(default_factory=dict)
    basis: Literal["LITERATURE", "MEASURED"] = "LITERATURE"
    reference: str = ""
    patient_specific: bool = False


class SolverSummary(_Base):
    converged: bool
    iterations: int = 0
    final_residual: Optional[float] = None
    n_nodes: int = 0
    n_tets: int = 0
    wall_time_s: float = 0.0
    n_free_dofs: Optional[int] = None


class QualitySummary(_Base):
    inverted_elements_before: int = 0
    inverted_elements_after: int = 0
    min_detJ_after: Optional[float] = None
    min_scaled_jacobian_before: Optional[float] = None


class DisplacementStats(_Base):
    max: float = 0.0
    mean: float = 0.0
    p95: float = 0.0


class EnsembleSummary(_Base):
    n_samples: int = 0
    max_std_mm: Optional[float] = None


class SimulationSummary(_Base):
    simulation_id: str = Field(default_factory=_uuid)
    procedure: str = "genioplasty"
    plan: GenioplastyPlan
    status: Literal["succeeded", "failed"]
    created_at: str = Field(default_factory=utcnow_iso)
    engine_version: str = ENGINE_VERSION
    material_model: Literal["linear", "neo_hookean"] = "neo_hookean"
    materials: list[MaterialSummary] = Field(default_factory=list)
    solver: Optional[SolverSummary] = None
    quality: Optional[QualitySummary] = None
    deformed_layer_ids: list[str] = Field(default_factory=list)
    displacement_stats_mm: Optional[DisplacementStats] = None
    ensemble: Optional[EnsembleSummary] = None
    data_status: DataStatus = DataStatus.ESTIMATED
    warnings: list[str] = Field(default_factory=lambda: ["Not clinically validated"])
    synthetic_input: bool = False  # an input layer/source is synthetic / phantom data
    domain: Optional[dict[str, Any]] = None  # computational-domain crop (fdt_planning), if any


class RegistrationSummary(_Base):
    registration_id: str = Field(default_factory=_uuid)
    parent_study_id: str
    fixed_source_id: str
    moving_source_id: str
    method: Literal["landmarks", "surface_icp", "mutual_information"]
    matrix_moving_to_fixed_lps: list[list[float]]
    iterations: int = Field(ge=1)
    metrics: dict[str, Any] = Field(default_factory=dict)
    input_sha256: list[str] = Field(default_factory=list)
    moved_layer_ids: list[str] = Field(default_factory=list)
    data_status: Literal["ESTIMATED"] = "ESTIMATED"
    warnings: list[str] = Field(default_factory=list)
    synthetic_input: bool = False  # an input source is synthetic / phantom data
    created_at: str = Field(default_factory=utcnow_iso)
    engine_version: str = ENGINE_VERSION


class StudyManifest(_Base):
    schema_version: str = SCHEMA_VERSION
    engine_version: str = ENGINE_VERSION
    study_id: str = Field(default_factory=_uuid)
    created_at: str = Field(default_factory=utcnow_iso)
    sources: list[SourceRecord] = Field(default_factory=list)
    layers: list[Layer] = Field(default_factory=list)
    qc: QCReport = Field(default_factory=QCReport)
    simulations: list[SimulationSummary] = Field(default_factory=list)
    registrations: list[RegistrationSummary] = Field(default_factory=list)


# --------------------------------------------------------------------------- synthetic-data helpers
# Single rule for "derived from synthetic input", shared by ingestion, reconstruction and the API.

SYNTHETIC_ISSUE_CODE = "SYNTHETIC_DATA"
SYNTHETIC_NOTE = "SYNTHETIC DATA: derived from synthetic/phantom input; not patient measurements."


def is_synthetic_input(source_ids, sources) -> bool:
    """True when any of ``source_ids`` is a synthetic source in ``sources`` (an iterable of SourceRecord)."""
    wanted = set(source_ids or [])
    return any(s.synthetic for s in sources if s.id in wanted)


def with_synthetic_note(notes) -> list[str]:
    """``notes`` as a new list that starts with SYNTHETIC_NOTE (present once)."""
    return [SYNTHETIC_NOTE] + [n for n in (notes or []) if n != SYNTHETIC_NOTE]


__all__ = [n for n in dir() if not n.startswith("_") and n not in
           ("annotations", "uuid", "datetime", "timezone", "Enum", "Any", "Literal", "Optional",
            "BaseModel", "ConfigDict", "Field", "field_validator", "model_validator")] + ["utcnow_iso"]
