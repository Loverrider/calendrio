/**
 * Types mirroring docs/ARCHITECTURE.md sections 3 and 5 (contract v0.1).
 * Keep in sync with the contract; do not add fields the backend does not promise
 * unless they are marked optional.
 */

export type DataStatus = 'MEASURED' | 'SEGMENTED' | 'ESTIMATED' | 'MISSING';
export type AnatomicalClass = 'SKELETAL' | 'CARTILAGINOUS' | 'MUSCULAR' | 'SOFT_TISSUE' | 'OTHER';
export type Representation = 'VOLUME' | 'LABEL_VOLUME' | 'SURFACE_MESH' | 'TET_MESH' | 'NONE';
export type AcquisitionMethod =
  | 'CT'
  | 'CBCT'
  | 'MR'
  | 'SURFACE_SCAN'
  | 'SEGMENTATION_FILE'
  | 'DERIVED'
  | 'UNKNOWN';
export type Severity = 'INFO' | 'WARNING' | 'ERROR';
export type SourceFormat =
  | 'DICOM'
  | 'DICOM_SEG'
  | 'NIFTI'
  | 'NRRD'
  | 'METAIMAGE'
  | 'GLTF'
  | 'OBJ'
  | 'PLY'
  | 'STL'
  | 'VTK'
  | 'MSH'
  | 'JSON'
  | 'ARCHIVE';
export type SourceKind = 'VOLUME' | 'LABEL_VOLUME' | 'SURFACE_MESH' | 'TET_MESH' | 'METADATA';

export type Vec3 = [number, number, number];
export type Matrix4Rows = [number[], number[], number[], number[]] | number[][];

export interface VolumeGeometry {
  shape_zyx: [number, number, number];
  spacing_mm: Vec3;
  origin_mm: Vec3;
  direction: number[][];
  anisotropy_ratio: number;
}

export interface SourceRecord {
  id: string;
  filename: string;
  format: SourceFormat;
  sha256: string;
  size_bytes: number;
  modality: AcquisitionMethod | string | null;
  kind: SourceKind;
  metadata: Record<string, unknown>;
  geometry: VolumeGeometry | null;
  frame_declared: 'LPS' | 'RAS' | null;
  unit_declared: 'mm' | 'm' | 'cm' | null;
  member_files: string[];
  warnings: string[];
}

export interface ProvenanceStep {
  step: string;
  engine: string;
  engine_version: string;
  params: Record<string, unknown>;
  input_sha256: string[];
  timestamp: string;
}

export interface BiomechanicalProperties {
  model: string;
  params: Record<string, unknown>;
  basis: 'LITERATURE' | 'MEASURED';
  reference: string;
  patient_specific: boolean;
}

export interface LayerUncertainty {
  kind: string;
  value_mm: number;
  basis: string;
}

export interface GeometryStats {
  n_vertices: number;
  n_faces: number;
  bbox_min_mm: Vec3;
  bbox_max_mm: Vec3;
  surface_area_mm2: number;
  volume_mm3: number | null;
  watertight: boolean;
}

export interface Layer {
  id: string;
  name: string;
  structure: string;
  anatomical_class: AnatomicalClass;
  data_status: DataStatus;
  representation: Representation;
  acquisition_method: AcquisitionMethod;
  source_ids: string[];
  resolution_mm: number[] | null;
  transform: number[][];
  provenance: ProvenanceStep[];
  biomechanical_properties: BiomechanicalProperties | null;
  uncertainty: LayerUncertainty | null;
  adjacent_layer_ids: string[];
  geometry_stats: GeometryStats | null;
  artifact: string | null;
  notes: string[];
}

export interface QCIssue {
  severity: Severity;
  code: string;
  message: string;
  source_id: string | null;
  layer_id: string | null;
}

export interface MaterialRecord {
  label: string;
  model: string;
  params: Record<string, unknown>;
  basis: 'LITERATURE' | 'MEASURED' | string;
  reference: string;
  patient_specific: boolean;
}

export type MaterialModel = 'linear' | 'neo_hookean';

export interface GenioplastyPlan {
  plane_point_mm: Vec3;
  plane_normal: Vec3;
  translation_mm: Vec3;
  rotation_deg: Vec3;
  roi_radius_mm: number;
}

export interface SimulationSummary {
  simulation_id: string;
  procedure: string;
  plan: GenioplastyPlan;
  status: 'succeeded' | 'failed';
  created_at: string;
  engine_version: string;
  material_model: MaterialModel | string;
  materials: MaterialRecord[];
  solver: {
    converged: boolean;
    iterations: number;
    final_residual: number;
    n_nodes: number;
    n_tets: number;
    wall_time_s: number;
  };
  quality: {
    inverted_elements_before: number;
    inverted_elements_after: number;
    min_detJ_after: number;
    min_scaled_jacobian_before: number;
  };
  deformed_layer_ids: string[];
  displacement_stats_mm: { max: number; mean: number; p95: number };
  ensemble: { n_samples: number; max_std_mm: number | null } | null;
  data_status: 'ESTIMATED' | string;
  warnings: string[];
}

export interface StudyManifest {
  schema_version: string;
  engine_version: string;
  study_id: string;
  created_at: string;
  sources: SourceRecord[];
  layers: Layer[];
  qc: { issues: QCIssue[] };
  simulations: SimulationSummary[];
  registrations?: RegistrationSummary[];
}

// ---- HTTP API (section 5) ----

export interface HealthResponse {
  status: string;
  engine_version: string;
}

export interface CreateStudyResponse {
  study_id: string;
  job_id: string;
}

export interface StudyListItem {
  study_id: string;
  created_at: string;
  n_sources: number;
  n_layers: number;
  status: string;
}

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
export type JobKind = 'ingestion' | 'simulation' | 'registration';

export interface Job {
  job_id: string;
  kind: JobKind;
  status: JobStatus;
  progress: number;
  stage: string;
  error: string | null;
  result: Record<string, unknown> | null;
}

export const TERMINAL_JOB_STATUSES: readonly JobStatus[] = ['succeeded', 'failed', 'cancelled'];

export interface GenioplastyDefaults {
  available: boolean;
  reason: string | null;
  plan: GenioplastyPlan | null;
  basis: 'HEURISTIC_UNREVIEWED' | string;
}

export interface SimulationRequest {
  procedure: 'genioplasty';
  plan: GenioplastyPlan;
  material_model: MaterialModel;
  ensemble_samples: number;
  target_edge_mm: number;
}

export interface CreateSimulationResponse {
  simulation_id: string;
  job_id: string;
}

export type RegistrationMethod = 'landmarks' | 'surface_icp' | 'mutual_information';

export interface RegistrationRequest {
  method: RegistrationMethod;
  fixed_source_id: string;
  moving_source_id: string;
  fixed_layer_id?: string;
  moving_layer_id?: string;
  fixed_landmarks_mm?: Vec3[];
  moving_landmarks_mm?: Vec3[];
  validation_fixed_mm?: Vec3[];
  validation_moving_mm?: Vec3[];
  max_rms_mm?: number;
}

export interface RegistrationSummary {
  registration_id: string;
  parent_study_id: string;
  fixed_source_id: string;
  moving_source_id: string;
  method: RegistrationMethod;
  matrix_moving_to_fixed_lps: number[][];
  metrics: Record<string, unknown>;
  iterations: number;
  data_status: 'ESTIMATED';
  warnings: string[];
}

export interface CreateRegistrationResponse {
  derived_study_id: string;
  job_id: string;
}
