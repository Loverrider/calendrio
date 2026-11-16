import { create } from 'zustand';
import type {
  GenioplastyDefaults,
  GenioplastyPlan,
  Job,
  MaterialModel,
  SimulationSummary,
  StudyManifest,
  Vec3,
} from '../api/types';
import type { AnatomicalAxis } from '../core/lps';
import { AXIS_LPS_INDEX } from '../core/lps';
import type { CameraPoseLps, ClippingState, SessionFile, SessionSnapshot } from '../core/session';
import type { BeforeAfterLayout, LayerUi, ViewMode } from '../core/viewModes';
import { hasMesh, modeAvailability } from '../core/viewModes';

export type Screen = 'intake' | 'overview' | 'workspace';

export interface JobEntry {
  id: string;
  kind: Job['kind'];
  label: string;
  status: Job['status'];
  progress: number;
  stage: string;
  error: string | null;
  startedAt: number;
}

export interface ProcedureForm {
  plan: GenioplastyPlan;
  material_model: MaterialModel;
  ensemble_samples: number;
  target_edge_mm: number;
}

export interface PickReadout {
  layerId: string;
  layerName: string;
  point: Vec3;
}

export type MeshState = 'loading' | 'ready' | 'error';

export type DefaultsState =
  | { state: 'idle' }
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; defaults: GenioplastyDefaults };

// Linear by default: neo-Hookean at a 4 mm edge exceeds the server's degree-of-freedom
// guard on a head-sized volume, so the untouched form would always be rejected.
export const DEFAULT_PROCEDURE_PARAMS = {
  material_model: 'linear' as MaterialModel,
  ensemble_samples: 0,
  target_edge_mm: 4,
};

export interface StudyState {
  screen: Screen;
  manifest: StudyManifest | null;

  layerUi: Record<string, LayerUi>;
  soloId: string | null;
  selectedLayerId: string | null;
  drawerLayerId: string | null;

  viewMode: ViewMode;
  beforeAfterLayout: BeforeAfterLayout;
  clipping: ClippingState;

  /** Incremented when viewports should refit the camera to visible layers. */
  fitToken: number;
  /** One-shot camera restore request (session import). */
  cameraRequest: { pose: CameraPoseLps; nonce: number } | null;

  meshStatus: Record<string, { state: MeshState; error?: string }>;
  meshVersion: number;
  deformedLayerIds: string[];
  /** [min,max] in mm computed from loaded deformed meshes; null when attribute absent. */
  scalarRanges: { displacement: [number, number] | null; uncertainty: [number, number] | null };

  simulation: SimulationSummary | null;
  procedure: ProcedureForm | null;
  defaults: DefaultsState;
  jobs: JobEntry[];

  measureMode: boolean;
  measurePoints: Vec3[];
  pickPlaneMode: boolean;
  lastPick: PickReadout | null;

  // actions
  setScreen(s: Screen): void;
  loadStudy(m: StudyManifest): void;
  closeStudy(): void;
  setLayerVisible(id: string, v: boolean): void;
  setLayerOpacity(id: string, o: number): void;
  toggleSolo(id: string): void;
  selectLayer(id: string | null): void;
  openDrawer(id: string | null): void;
  setViewMode(m: ViewMode): void;
  setBeforeAfterLayout(l: BeforeAfterLayout): void;
  setClipping(c: Partial<ClippingState>): void;
  setClipAxis(a: AnatomicalAxis): void;
  requestFit(): void;
  setMeshStatus(key: string, st: { state: MeshState; error?: string }): void;
  bumpMeshVersion(): void;
  setDeformedMeshes(ids: string[], ranges: StudyState['scalarRanges']): void;
  setSimulation(s: SimulationSummary | null): void;
  setDefaults(d: DefaultsState): void;
  setProcedure(p: ProcedureForm | null): void;
  patchProcedure(p: Partial<Omit<ProcedureForm, 'plan'>>): void;
  patchPlan(p: Partial<GenioplastyPlan>): void;
  upsertJob(j: Partial<JobEntry> & { id: string }): void;
  clearFinishedJobs(): void;
  setMeasureMode(on: boolean): void;
  addMeasurePoint(p: Vec3): void;
  clearMeasure(): void;
  setPickPlaneMode(on: boolean): void;
  setLastPick(p: PickReadout | null): void;
  snapshotSession(camera: CameraPoseLps | null): SessionSnapshot | null;
  applySession(s: SessionFile): void;
}

/** LPS [min,max] of all layers with geometry along an anatomical axis (from manifest geometry_stats). */
export function axisRangeMm(m: StudyManifest | null, axis: AnatomicalAxis): [number, number] {
  const i = AXIS_LPS_INDEX[axis];
  let lo = Infinity;
  let hi = -Infinity;
  for (const l of m?.layers ?? []) {
    const g = l.geometry_stats;
    if (!g || !hasMesh(l)) continue;
    lo = Math.min(lo, g.bbox_min_mm[i]);
    hi = Math.max(hi, g.bbox_max_mm[i]);
  }
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return [-100, 100];
  return [lo, hi];
}

const centre = (r: [number, number]) => (r[0] + r[1]) / 2;

const initialClipping = (): ClippingState => ({ axis: 'sagittal', position_mm: 0, flip: false });

let nonce = 0;

const base = {
  manifest: null,
  layerUi: {},
  soloId: null,
  selectedLayerId: null,
  drawerLayerId: null,
  viewMode: 'anatomical' as ViewMode,
  beforeAfterLayout: 'side_by_side' as BeforeAfterLayout,
  clipping: initialClipping(),
  cameraRequest: null,
  meshStatus: {},
  deformedLayerIds: [] as string[],
  scalarRanges: { displacement: null, uncertainty: null } as StudyState['scalarRanges'],
  simulation: null,
  procedure: null,
  defaults: { state: 'idle' } as DefaultsState,
  jobs: [] as JobEntry[],
  measureMode: false,
  measurePoints: [] as Vec3[],
  pickPlaneMode: false,
  lastPick: null,
};

export const useStudyStore = create<StudyState>((set, get) => ({
  screen: 'intake',
  fitToken: 0,
  meshVersion: 0,
  ...base,

  setScreen: (screen) => set({ screen }),

  loadStudy: (m) => {
    const layerUi: Record<string, LayerUi> = {};
    for (const l of m.layers) layerUi[l.id] = { visible: hasMesh(l), opacity: 1 };
    set((s) => ({
      ...base,
      jobs: [],
      manifest: m,
      layerUi,
      clipping: { axis: 'sagittal', position_mm: centre(axisRangeMm(m, 'sagittal')), flip: false },
      screen: 'overview',
      fitToken: s.fitToken + 1,
      meshVersion: s.meshVersion + 1,
    }));
  },

  closeStudy: () => set((s) => ({ ...base, screen: 'intake', fitToken: s.fitToken + 1, meshVersion: s.meshVersion + 1 })),

  setLayerVisible: (id, v) =>
    set((s) => ({ layerUi: { ...s.layerUi, [id]: { ...(s.layerUi[id] ?? { opacity: 1 }), visible: v } } })),
  setLayerOpacity: (id, o) =>
    set((s) => ({ layerUi: { ...s.layerUi, [id]: { ...(s.layerUi[id] ?? { visible: true }), opacity: Math.min(1, Math.max(0, o)) } } })),
  toggleSolo: (id) => set((s) => ({ soloId: s.soloId === id ? null : id, fitToken: s.fitToken + 1 })),
  selectLayer: (id) => set({ selectedLayerId: id }),
  openDrawer: (id) => set({ drawerLayerId: id, selectedLayerId: id ?? get().selectedLayerId }),

  setViewMode: (mode) => {
    const s = get();
    const av = modeAvailability(mode, {
      hasSimulation: s.simulation !== null,
      hasEnsemble: (s.simulation?.ensemble?.n_samples ?? 0) > 0,
      deformedLayerIds: new Set(s.deformedLayerIds),
    });
    if (!av.enabled) return;
    set({ viewMode: mode, fitToken: s.fitToken + 1 });
  },
  setBeforeAfterLayout: (l) => set({ beforeAfterLayout: l }),
  setClipping: (c) => set((s) => ({ clipping: { ...s.clipping, ...c } })),
  setClipAxis: (axis) =>
    set((s) => ({ clipping: { ...s.clipping, axis, position_mm: centre(axisRangeMm(s.manifest, axis)) } })),
  requestFit: () => set((s) => ({ fitToken: s.fitToken + 1 })),

  setMeshStatus: (key, st) => set((s) => ({ meshStatus: { ...s.meshStatus, [key]: st } })),
  bumpMeshVersion: () => set((s) => ({ meshVersion: s.meshVersion + 1 })),
  setDeformedMeshes: (ids, ranges) => set((s) => ({ deformedLayerIds: ids, scalarRanges: ranges, meshVersion: s.meshVersion + 1 })),

  setSimulation: (sim) =>
    set((s) => {
      const fallback = sim === null && ['displacement', 'uncertainty', 'before_after'].includes(s.viewMode);
      return {
        simulation: sim,
        viewMode: fallback ? 'anatomical' : s.viewMode,
        ...(sim === null ? { deformedLayerIds: [], scalarRanges: { displacement: null, uncertainty: null } } : {}),
      };
    }),

  setDefaults: (defaults) => set({ defaults }),
  setProcedure: (procedure) => set({ procedure }),
  patchProcedure: (p) => set((s) => (s.procedure ? { procedure: { ...s.procedure, ...p } } : {})),
  patchPlan: (p) => set((s) => (s.procedure ? { procedure: { ...s.procedure, plan: { ...s.procedure.plan, ...p } } } : {})),

  upsertJob: (j) =>
    set((s) => {
      const i = s.jobs.findIndex((x) => x.id === j.id);
      if (i < 0) {
        const entry: JobEntry = {
          kind: 'simulation',
          label: j.id,
          status: 'queued',
          progress: 0,
          stage: '',
          error: null,
          startedAt: Date.now(),
          ...j,
        };
        return { jobs: [...s.jobs, entry] };
      }
      const jobs = s.jobs.slice();
      jobs[i] = { ...jobs[i], ...j };
      return { jobs };
    }),
  clearFinishedJobs: () => set((s) => ({ jobs: s.jobs.filter((j) => j.status === 'queued' || j.status === 'running') })),

  setMeasureMode: (on) => set({ measureMode: on, pickPlaneMode: on ? false : get().pickPlaneMode }),
  addMeasurePoint: (p) => set((s) => ({ measurePoints: s.measurePoints.length >= 2 ? [p] : [...s.measurePoints, p] })),
  clearMeasure: () => set({ measurePoints: [] }),
  setPickPlaneMode: (on) => set({ pickPlaneMode: on, measureMode: on ? false : get().measureMode }),
  setLastPick: (lastPick) => set({ lastPick }),

  snapshotSession: (camera) => {
    const s = get();
    if (!s.manifest) return null;
    return {
      study_id: s.manifest.study_id,
      schema_version: s.manifest.schema_version,
      engine_version: s.manifest.engine_version,
      view_mode: s.viewMode,
      before_after_layout: s.beforeAfterLayout,
      solo_layer_id: s.soloId,
      layers: s.layerUi,
      camera,
      clipping: s.clipping,
      simulation:
        s.simulation && s.procedure
          ? {
              simulation_id: s.simulation.simulation_id,
              procedure: s.simulation.procedure,
              plan: s.simulation.plan,
              params: {
                material_model: s.simulation.material_model === 'linear' ? 'linear' : 'neo_hookean',
                ensemble_samples: s.simulation.ensemble?.n_samples ?? s.procedure.ensemble_samples,
                target_edge_mm: s.procedure.target_edge_mm,
              },
            }
          : null,
    };
  },

  /**
   * Applies everything in a session file that does not need the network. The caller loads the
   * simulation (by id) afterwards; the view mode is restored here directly (no availability guard)
   * and corrected by the caller if the simulation cannot be restored.
   */
  applySession: (sf) =>
    set((s) => {
      if (!s.manifest) return {};
      const layerUi: Record<string, LayerUi> = { ...s.layerUi };
      for (const l of s.manifest.layers) {
        const u = sf.layers[l.id];
        if (u) layerUi[l.id] = { visible: u.visible && hasMesh(l), opacity: u.opacity };
      }
      const solo = sf.solo_layer_id && s.manifest.layers.some((l) => l.id === sf.solo_layer_id) ? sf.solo_layer_id : null;
      const procedure: ProcedureForm | null = sf.simulation
        ? { plan: sf.simulation.plan, ...sf.simulation.params }
        : s.procedure;
      return {
        layerUi,
        soloId: solo,
        viewMode: sf.view_mode,
        beforeAfterLayout: sf.before_after_layout,
        clipping: sf.clipping,
        procedure,
        cameraRequest: sf.camera ? { pose: sf.camera, nonce: ++nonce } : null,
      };
    }),
}));
