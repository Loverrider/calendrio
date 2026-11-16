import { describe, expect, it } from 'vitest';
import type { Layer } from '../api/types';
import {
  emptyStateMessage,
  modeAvailability,
  resolveAppearance,
  viewportPlan,
  visibleLayerIds,
  SKIN_OPACITY,
  type LayerUi,
} from './viewModes';

function mk(id: string, over: Partial<Layer>): Layer {
  return {
    id,
    name: id,
    structure: id,
    anatomical_class: 'SOFT_TISSUE',
    data_status: 'SEGMENTED',
    representation: 'SURFACE_MESH',
    acquisition_method: 'CT',
    source_ids: [],
    resolution_mm: null,
    transform: [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
    provenance: [],
    biomechanical_properties: null,
    uncertainty: null,
    adjacent_layer_ids: [],
    geometry_stats: null,
    artifact: `layers/${id}.glb`,
    notes: [],
    ...over,
  };
}

const bone = mk('bone', { anatomical_class: 'SKELETAL' });
const skin = mk('skin', { structure: 'skin', name: 'Skin', data_status: 'MEASURED', acquisition_method: 'SURFACE_SCAN' });
const muscle = mk('muscle', { anatomical_class: 'MUSCULAR', data_status: 'MISSING', representation: 'NONE', artifact: null });
const layers = [bone, skin, muscle];
const ui = (): Record<string, LayerUi> => ({
  bone: { visible: true, opacity: 1 },
  skin: { visible: true, opacity: 1 },
  muscle: { visible: false, opacity: 1 },
});
const base = { layers, ui: ui(), soloId: null };

describe('resolveAppearance', () => {
  it('anatomical: all layers with geometry are visible and opaque; MISSING never visible', () => {
    const a = resolveAppearance({ ...base, mode: 'anatomical' });
    expect(visibleLayerIds(a).sort()).toEqual(['bone', 'skin']);
    expect(a.bone.opacity).toBe(1);
    expect(a.muscle.visible).toBe(false);
  });

  it('transparent skin: skin ~0.25 with depthWrite off and later render order', () => {
    const a = resolveAppearance({ ...base, mode: 'transparent_skin' });
    expect(a.skin.opacity).toBe(SKIN_OPACITY);
    expect(a.skin.depthWrite).toBe(false);
    expect(a.skin.renderOrder).toBeGreaterThan(a.bone.renderOrder);
    expect(a.bone.opacity).toBe(1);
    expect(a.bone.depthWrite).toBe(true);
  });

  it('skeletal / soft tissue show only their class', () => {
    expect(visibleLayerIds(resolveAppearance({ ...base, mode: 'skeletal' }))).toEqual(['bone']);
    expect(visibleLayerIds(resolveAppearance({ ...base, mode: 'soft_tissue' }))).toEqual(['skin']);
  });

  it('muscular: nothing visible and an explanatory empty-state when no MUSCULAR geometry exists', () => {
    const a = resolveAppearance({ ...base, mode: 'muscular' });
    expect(visibleLayerIds(a)).toEqual([]);
    expect(emptyStateMessage('muscular', layers)).toMatch(/No MUSCULAR layer/);
    expect(emptyStateMessage('anatomical', layers)).toBeNull();
  });

  it('muscular shows a real muscle layer when present', () => {
    const m2 = mk('masseter', { anatomical_class: 'MUSCULAR' });
    const a = resolveAppearance({ mode: 'muscular', layers: [...layers, m2], ui: { ...ui(), masseter: { visible: true, opacity: 1 } }, soloId: null });
    expect(visibleLayerIds(a)).toEqual(['masseter']);
    expect(emptyStateMessage('muscular', [...layers, m2])).toBeNull();
  });

  it('respects user visibility/opacity and solo', () => {
    const u = ui();
    u.skin = { visible: false, opacity: 0.5 };
    u.bone.opacity = 0.4;
    const a = resolveAppearance({ mode: 'anatomical', layers, ui: u, soloId: null });
    expect(a.skin.visible).toBe(false);
    expect(a.bone.opacity).toBe(0.4);
    expect(a.bone.depthWrite).toBe(false);
    const s = resolveAppearance({ mode: 'anatomical', layers, ui: u, soloId: 'skin' });
    expect(visibleLayerIds(s)).toEqual(['skin']); // solo overrides the user's hide toggle
    // but solo never resurrects a MISSING layer
    expect(visibleLayerIds(resolveAppearance({ mode: 'anatomical', layers, ui: u, soloId: 'muscle' }))).toEqual([]);
  });

  it('displacement/uncertainty colour deformed layers and ghost the rest', () => {
    const a = resolveAppearance({ ...base, mode: 'displacement', deformedLayerIds: new Set(['skin']) });
    expect(a.skin.colorMode).toBe('displacement');
    expect(a.skin.opacity).toBe(1);
    expect(a.bone.colorMode).toBe('solid');
    expect(a.bone.opacity).toBeLessThan(0.3);
    expect(a.bone.depthWrite).toBe(false);
    const u = resolveAppearance({ ...base, mode: 'uncertainty', deformedLayerIds: new Set(['skin']) });
    expect(u.skin.colorMode).toBe('uncertainty');
  });

  it('cross section keeps all layers visible (clipping is applied by the engine)', () => {
    expect(visibleLayerIds(resolveAppearance({ ...base, mode: 'cross_section' })).sort()).toEqual(['bone', 'skin']);
  });

  it('ghost role (overlay) is faint and does not write depth', () => {
    const a = resolveAppearance({ ...base, mode: 'before_after', role: 'ghost' });
    expect(a.skin.opacity).toBeLessThan(0.3);
    expect(a.skin.depthWrite).toBe(false);
  });
});

describe('availability and viewport plans', () => {
  const none = { hasSimulation: false, hasEnsemble: false, deformedLayerIds: new Set<string>() };
  const sim = { hasSimulation: true, hasEnsemble: false, deformedLayerIds: new Set(['skin']) };
  const ens = { ...sim, hasEnsemble: true };

  it('photorealistic is always disabled with the required tooltip', () => {
    const a = modeAvailability('photorealistic', ens);
    expect(a.enabled).toBe(false);
    expect(a.reason).toBe('Requires the server-side cinematic rendering pipeline — not implemented');
  });
  it('simulation-dependent modes need a simulation; uncertainty also needs an ensemble', () => {
    expect(modeAvailability('displacement', none).enabled).toBe(false);
    expect(modeAvailability('before_after', none).enabled).toBe(false);
    expect(modeAvailability('displacement', sim).enabled).toBe(true);
    expect(modeAvailability('uncertainty', sim)).toMatchObject({ enabled: false });
    expect(modeAvailability('uncertainty', sim).reason).toMatch(/no ensemble/);
    expect(modeAvailability('uncertainty', ens).enabled).toBe(true);
    expect(modeAvailability('anatomical', none).enabled).toBe(true);
  });
  it('before/after uses two synchronised viewports (original | deformed) or one overlay', () => {
    const two = viewportPlan('before_after', 'side_by_side', true);
    expect(two.map((v) => [v.id, v.groups])).toEqual([['before', ['original']], ['after', ['deformed']]]);
    const one = viewportPlan('before_after', 'overlay', true);
    expect(one).toHaveLength(1);
    expect(one[0].groups).toEqual(['original', 'deformed']);
    expect(one[0].roles.original).toBe('ghost');
    expect(viewportPlan('before_after', 'side_by_side', false)).toHaveLength(1);
    expect(viewportPlan('displacement', 'side_by_side', true)[0].groups).toEqual(['deformed']);
    expect(viewportPlan('anatomical', 'side_by_side', true)[0].groups).toEqual(['original']);
  });
});
