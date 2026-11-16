import { beforeEach, describe, expect, it } from 'vitest';
import type { Layer, SimulationSummary, StudyManifest } from '../api/types';
import { useStudyStore } from '../store/studyStore';
import { buildSession, parseSession, SessionParseError } from './session';

function layer(id: string, over: Partial<Layer> = {}): Layer {
  return {
    id, name: id, structure: id, anatomical_class: 'SKELETAL', data_status: 'SEGMENTED', representation: 'SURFACE_MESH',
    acquisition_method: 'CT', source_ids: [], resolution_mm: null,
    transform: [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
    provenance: [], biomechanical_properties: null, uncertainty: null, adjacent_layer_ids: [],
    geometry_stats: { n_vertices: 1, n_faces: 1, bbox_min_mm: [-50, -90, -60], bbox_max_mm: [50, 10, 70], surface_area_mm2: 1, volume_mm3: null, watertight: false },
    artifact: `layers/${id}.glb`, notes: [], ...over,
  };
}

const manifest: StudyManifest = {
  schema_version: '0.1', engine_version: '0.1.0', study_id: 'study-1', created_at: '2024-01-01T00:00:00Z',
  sources: [], layers: [layer('bone'), layer('skin', { anatomical_class: 'SOFT_TISSUE', structure: 'skin' })],
  qc: { issues: [] }, simulations: [],
};

const sim = {
  simulation_id: 'sim-1', procedure: 'genioplasty',
  plan: { plane_point_mm: [1, 2, 3], plane_normal: [0, 0, 1], translation_mm: [0, -3, 0], rotation_deg: [1, 0, 0], roi_radius_mm: 35 },
  material_model: 'linear', ensemble_samples: 0, ensemble: { n_samples: 8, max_std_mm: 0.2 },
} as unknown as SimulationSummary;

describe('session export/import', () => {
  beforeEach(() => {
    useStudyStore.getState().closeStudy();
    useStudyStore.getState().loadStudy(manifest);
  });

  it('round-trips view state through JSON', () => {
    const s = useStudyStore.getState();
    s.setLayerVisible('skin', false);
    s.setLayerOpacity('bone', 0.4);
    s.toggleSolo('bone');
    s.setViewMode('cross_section');
    s.setClipAxis('coronal');
    s.setClipping({ position_mm: -12.5, flip: true });
    s.setBeforeAfterLayout('overlay');
    s.setProcedure({ plan: sim.plan, material_model: 'linear', ensemble_samples: 8, target_edge_mm: 3 });
    s.setSimulation(sim);
    const camera = { position: [10, -300, 20] as [number, number, number], target: [0, -40, 10] as [number, number, number] };

    const snap = useStudyStore.getState().snapshotSession(camera)!;
    const text = JSON.stringify(buildSession(snap, new Date('2025-01-01T00:00:00Z')));
    const parsed = parseSession(text);

    expect(parsed.study_id).toBe('study-1');
    expect(parsed.engine_version).toBe('0.1.0');
    expect(parsed.schema_version).toBe('0.1');
    expect(parsed.simulation).toMatchObject({ simulation_id: 'sim-1', plan: sim.plan, params: { material_model: 'linear', ensemble_samples: 8, target_edge_mm: 3 } });

    // wipe state, then restore
    useStudyStore.getState().loadStudy(manifest);
    expect(useStudyStore.getState().viewMode).toBe('anatomical');
    useStudyStore.getState().applySession(parsed);
    const r = useStudyStore.getState();
    expect(r.layerUi.skin.visible).toBe(false);
    expect(r.layerUi.bone.opacity).toBe(0.4);
    expect(r.soloId).toBe('bone');
    expect(r.viewMode).toBe('cross_section');
    expect(r.clipping).toEqual({ axis: 'coronal', position_mm: -12.5, flip: true });
    expect(r.beforeAfterLayout).toBe('overlay');
    expect(r.cameraRequest?.pose).toEqual(camera);
    expect(r.procedure?.plan).toEqual(sim.plan);
    expect(r.procedure?.target_edge_mm).toBe(3);
  });

  it('ignores layer ids unknown to the manifest and never shows MISSING layers', () => {
    const m2: StudyManifest = { ...manifest, layers: [layer('bone'), layer('muscle', { data_status: 'MISSING', representation: 'NONE', artifact: null })] };
    useStudyStore.getState().loadStudy(m2);
    const snap = useStudyStore.getState().snapshotSession(null)!;
    const parsed = parseSession(JSON.stringify(buildSession({ ...snap, layers: { ...snap.layers, muscle: { visible: true, opacity: 1 }, ghost: { visible: true, opacity: 1 } } })));
    useStudyStore.getState().applySession(parsed);
    const r = useStudyStore.getState();
    expect(r.layerUi.muscle.visible).toBe(false);
    expect('ghost' in r.layerUi).toBe(false);
  });

  it('rejects malformed files with readable errors', () => {
    expect(() => parseSession('not json')).toThrow(SessionParseError);
    expect(() => parseSession('{"kind":"other"}')).toThrow(/Not a session file/);
    const good = buildSession(useStudyStore.getState().snapshotSession(null)!);
    expect(() => parseSession(JSON.stringify({ ...good, view_mode: 'nope' }))).toThrow(/view_mode/);
    expect(() => parseSession(JSON.stringify({ ...good, session_version: 99 }))).toThrow(/session_version/);
    expect(() => parseSession(JSON.stringify({ ...good, clipping: { axis: 'x' } }))).toThrow(/clipping/);
  });
});
