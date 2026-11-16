import type { GenioplastyPlan, MaterialModel, Vec3 } from '../api/types';
import type { AnatomicalAxis } from './lps';
import type { BeforeAfterLayout, LayerUi, ViewMode } from './viewModes';
import { VIEW_MODES } from './viewModes';

export const SESSION_KIND = 'fdt-session';
export const SESSION_VERSION = 1;

/** Camera pose in canonical LPS mm (position + look-at target; the up vector is always Superior). */
export interface CameraPoseLps {
  position: Vec3;
  target: Vec3;
}

export interface ClippingState {
  axis: AnatomicalAxis;
  position_mm: number;
  flip: boolean;
}

export interface ProcedureParams {
  material_model: MaterialModel;
  ensemble_samples: number;
  target_edge_mm: number;
}

export interface SessionFile {
  kind: typeof SESSION_KIND;
  session_version: number;
  exported_at: string;
  study_id: string;
  schema_version: string;
  engine_version: string;
  view_mode: ViewMode;
  before_after_layout: BeforeAfterLayout;
  solo_layer_id: string | null;
  layers: Record<string, LayerUi>;
  camera: CameraPoseLps | null;
  clipping: ClippingState;
  simulation: null | {
    simulation_id: string;
    procedure: string;
    plan: GenioplastyPlan;
    params: ProcedureParams;
  };
}

export type SessionSnapshot = Omit<SessionFile, 'kind' | 'session_version' | 'exported_at'>;

export function buildSession(s: SessionSnapshot, now: Date = new Date()): SessionFile {
  return {
    kind: SESSION_KIND,
    session_version: SESSION_VERSION,
    exported_at: now.toISOString(),
    ...s,
  };
}

export class SessionParseError extends Error {
  constructor(msg: string) {
    super(msg);
    this.name = 'SessionParseError';
  }
}

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const isVec3 = (v: unknown): v is Vec3 => Array.isArray(v) && v.length === 3 && v.every(isNum);

/** Validate untrusted JSON and return a typed SessionFile. Throws SessionParseError with a readable reason. */
export function parseSession(text: string): SessionFile {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw new SessionParseError('File is not valid JSON.');
  }
  if (!isObj(raw) || raw.kind !== SESSION_KIND) throw new SessionParseError('Not a session file (missing kind "fdt-session").');
  if (raw.session_version !== SESSION_VERSION)
    throw new SessionParseError(`Unsupported session_version ${String(raw.session_version)}.`);
  if (typeof raw.study_id !== 'string' || !raw.study_id) throw new SessionParseError('Missing study_id.');
  const modes = VIEW_MODES.map((m) => m.id) as string[];
  if (typeof raw.view_mode !== 'string' || !modes.includes(raw.view_mode))
    throw new SessionParseError('Invalid view_mode.');
  if (!isObj(raw.layers)) throw new SessionParseError('Invalid layers.');
  const layers: Record<string, LayerUi> = {};
  for (const [id, v] of Object.entries(raw.layers)) {
    if (!isObj(v) || typeof v.visible !== 'boolean' || !isNum(v.opacity)) throw new SessionParseError(`Invalid layer state for ${id}.`);
    layers[id] = { visible: v.visible, opacity: Math.min(1, Math.max(0, v.opacity)) };
  }
  let camera: CameraPoseLps | null = null;
  if (raw.camera !== null && raw.camera !== undefined) {
    if (!isObj(raw.camera) || !isVec3(raw.camera.position) || !isVec3(raw.camera.target))
      throw new SessionParseError('Invalid camera.');
    camera = { position: raw.camera.position, target: raw.camera.target };
  }
  const c = raw.clipping;
  if (!isObj(c) || !['sagittal', 'coronal', 'axial'].includes(String(c.axis)) || !isNum(c.position_mm) || typeof c.flip !== 'boolean')
    throw new SessionParseError('Invalid clipping.');
  const clipping: ClippingState = { axis: c.axis as AnatomicalAxis, position_mm: c.position_mm, flip: c.flip };

  let simulation: SessionFile['simulation'] = null;
  if (raw.simulation !== null && raw.simulation !== undefined) {
    const s = raw.simulation;
    if (!isObj(s) || typeof s.simulation_id !== 'string' || !isObj(s.plan) || !isObj(s.params))
      throw new SessionParseError('Invalid simulation block.');
    const p = s.plan;
    if (!isVec3(p.plane_point_mm) || !isVec3(p.plane_normal) || !isVec3(p.translation_mm) || !isVec3(p.rotation_deg) || !isNum(p.roi_radius_mm))
      throw new SessionParseError('Invalid simulation plan.');
    const q = s.params;
    if ((q.material_model !== 'linear' && q.material_model !== 'neo_hookean') || !isNum(q.ensemble_samples) || !isNum(q.target_edge_mm))
      throw new SessionParseError('Invalid simulation params.');
    simulation = {
      simulation_id: s.simulation_id,
      procedure: typeof s.procedure === 'string' ? s.procedure : 'genioplasty',
      plan: {
        plane_point_mm: p.plane_point_mm,
        plane_normal: p.plane_normal,
        translation_mm: p.translation_mm,
        rotation_deg: p.rotation_deg,
        roi_radius_mm: p.roi_radius_mm,
      },
      params: {
        material_model: q.material_model,
        ensemble_samples: q.ensemble_samples,
        target_edge_mm: q.target_edge_mm,
      },
    };
  }
  return {
    kind: SESSION_KIND,
    session_version: SESSION_VERSION,
    exported_at: typeof raw.exported_at === 'string' ? raw.exported_at : '',
    study_id: raw.study_id,
    schema_version: typeof raw.schema_version === 'string' ? raw.schema_version : '',
    engine_version: typeof raw.engine_version === 'string' ? raw.engine_version : '',
    view_mode: raw.view_mode as ViewMode,
    before_after_layout: raw.before_after_layout === 'overlay' ? 'overlay' : 'side_by_side',
    solo_layer_id: typeof raw.solo_layer_id === 'string' ? raw.solo_layer_id : null,
    layers,
    camera,
    clipping,
    simulation,
  };
}
