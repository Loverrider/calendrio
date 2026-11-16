import type { Layer } from '../api/types';

export type ViewMode =
  | 'anatomical'
  | 'transparent_skin'
  | 'skeletal'
  | 'soft_tissue'
  | 'muscular'
  | 'cross_section'
  | 'displacement'
  | 'uncertainty'
  | 'before_after'
  | 'photorealistic';

export type BeforeAfterLayout = 'side_by_side' | 'overlay';
export type ColorMode = 'solid' | 'displacement' | 'uncertainty';
export type MeshGroup = 'original' | 'deformed';

export interface LayerUi {
  visible: boolean;
  opacity: number;
}

export interface LayerAppearance {
  visible: boolean;
  opacity: number;
  depthWrite: boolean;
  renderOrder: number;
  colorMode: ColorMode;
}

export interface ModeMeta {
  id: ViewMode;
  label: string;
  hint: string;
}

export const VIEW_MODES: ModeMeta[] = [
  { id: 'anatomical', label: 'Anatomical', hint: 'All layers with default colours by anatomical class' },
  { id: 'transparent_skin', label: 'Transparent Skin', hint: 'Skin at ~25% opacity, deeper layers visible' },
  { id: 'skeletal', label: 'Skeletal', hint: 'Only SKELETAL layers' },
  { id: 'soft_tissue', label: 'Soft Tissue', hint: 'Only SOFT_TISSUE layers' },
  { id: 'muscular', label: 'Muscular', hint: 'Only MUSCULAR layers' },
  { id: 'cross_section', label: 'Cross Section', hint: 'Clipping plane along an anatomical axis' },
  { id: 'displacement', label: 'Displacement', hint: 'Simulated |displacement| per vertex (mm)' },
  { id: 'uncertainty', label: 'Uncertainty', hint: 'Ensemble std of displacement per vertex (mm)' },
  { id: 'before_after', label: 'Before / After', hint: 'Original vs. simulated result' },
  { id: 'photorealistic', label: 'Photorealistic', hint: 'Requires the server-side cinematic rendering pipeline' },
];

export const SKIN_OPACITY = 0.25;
export const GHOST_OPACITY = 0.22;
export const MIN_VISIBLE_OPACITY = 0.02;

export interface SimulationAvailability {
  hasSimulation: boolean;
  hasEnsemble: boolean;
  /** layer ids that have a deformed mesh loaded */
  deformedLayerIds: ReadonlySet<string>;
}

export interface ModeAvailability {
  enabled: boolean;
  reason: string | null;
}

export function modeAvailability(mode: ViewMode, sim: SimulationAvailability): ModeAvailability {
  switch (mode) {
    case 'photorealistic':
      return {
        enabled: false,
        reason: 'Requires the server-side cinematic rendering pipeline — not implemented',
      };
    case 'displacement':
      return sim.hasSimulation
        ? { enabled: true, reason: null }
        : { enabled: false, reason: 'Run a simulation first' };
    case 'before_after':
      return sim.hasSimulation
        ? { enabled: true, reason: null }
        : { enabled: false, reason: 'Run a simulation first' };
    case 'uncertainty':
      if (!sim.hasSimulation) return { enabled: false, reason: 'Run a simulation first' };
      if (!sim.hasEnsemble)
        return {
          enabled: false,
          reason: 'The simulation has no ensemble (set ensemble samples > 0 to estimate uncertainty)',
        };
      return { enabled: true, reason: null };
    default:
      return { enabled: true, reason: null };
  }
}

export const hasMesh = (l: Layer): boolean => l.artifact !== null && l.data_status !== 'MISSING';

export const isSkinLayer = (l: Layer): boolean => /skin/i.test(l.structure) || /skin/i.test(l.name);

export interface ResolveInput {
  mode: ViewMode;
  layers: readonly Layer[];
  ui: Readonly<Record<string, LayerUi>>;
  soloId: string | null;
  /** Which mesh group this appearance is for. 'ghost' = overlay original under deformed. */
  role?: 'normal' | 'ghost';
  deformedLayerIds?: ReadonlySet<string>;
}

/** Does the mode itself permit this layer (before user toggles)? */
export function modeAllowsLayer(mode: ViewMode, l: Layer): boolean {
  switch (mode) {
    case 'skeletal':
      return l.anatomical_class === 'SKELETAL';
    case 'soft_tissue':
      return l.anatomical_class === 'SOFT_TISSUE';
    case 'muscular':
      return l.anatomical_class === 'MUSCULAR';
    default:
      return true;
  }
}

/**
 * Pure mapping (mode, user state) -> per-layer appearance. This is the single source of truth for
 * "what is visible/opaque in each view mode"; the three.js engine only applies the result.
 */
export function resolveAppearance(input: ResolveInput): Record<string, LayerAppearance> {
  const { mode, layers, ui, soloId, role = 'normal' } = input;
  const deformed = input.deformedLayerIds ?? new Set<string>();
  const out: Record<string, LayerAppearance> = {};
  for (const l of layers) {
    const u = ui[l.id] ?? { visible: true, opacity: 1 };
    let visible = hasMesh(l) && u.visible && modeAllowsLayer(mode, l);
    if (soloId !== null) visible = hasMesh(l) && modeAllowsLayer(mode, l) && l.id === soloId;
    let opacity = clamp01(u.opacity);
    let depthWrite = true;
    let renderOrder = 0;
    let colorMode: ColorMode = 'solid';

    if (mode === 'transparent_skin' && isSkinLayer(l)) {
      opacity = Math.min(opacity, SKIN_OPACITY);
      depthWrite = false;
      renderOrder = 10; // after opaque layers
    }
    if (mode === 'displacement' || mode === 'uncertainty') {
      if (deformed.has(l.id)) {
        colorMode = mode;
      } else {
        // not simulated: show as faint context so the heat-map layers stand out
        opacity = Math.min(opacity, GHOST_OPACITY);
        depthWrite = false;
        renderOrder = 5;
      }
    }
    if (role === 'ghost') {
      opacity = Math.min(opacity, GHOST_OPACITY);
      depthWrite = false;
      renderOrder = 5;
    }
    if (opacity < MIN_VISIBLE_OPACITY) visible = false;
    if (opacity < 1) depthWrite = depthWrite && opacity >= 0.98;
    out[l.id] = { visible, opacity, depthWrite, renderOrder, colorMode };
  }
  return out;
}

export function visibleLayerIds(ap: Record<string, LayerAppearance>): string[] {
  return Object.keys(ap).filter((id) => ap[id].visible);
}

/** Which viewports/mesh groups a mode needs. */
export interface ViewportPlan {
  id: 'main' | 'before' | 'after';
  label?: string;
  groups: MeshGroup[];
  /** role per group */
  roles: Partial<Record<MeshGroup, 'normal' | 'ghost'>>;
}

export function viewportPlan(mode: ViewMode, layout: BeforeAfterLayout, hasSimulation: boolean): ViewportPlan[] {
  if (mode === 'before_after' && hasSimulation) {
    if (layout === 'overlay')
      return [{ id: 'main', groups: ['original', 'deformed'], roles: { original: 'ghost', deformed: 'normal' } }];
    return [
      { id: 'before', label: 'Before (original)', groups: ['original'], roles: { original: 'normal' } },
      { id: 'after', label: 'After (simulated, ESTIMATED)', groups: ['deformed'], roles: { deformed: 'normal' } },
    ];
  }
  if ((mode === 'displacement' || mode === 'uncertainty') && hasSimulation) {
    return [{ id: 'main', groups: ['deformed'], roles: { deformed: 'normal' } }];
  }
  return [{ id: 'main', groups: ['original'], roles: { original: 'normal' } }];
}

/** Message shown instead of the scene when a mode shows nothing. */
export function emptyStateMessage(mode: ViewMode, layers: readonly Layer[]): string | null {
  const meshLayers = layers.filter(hasMesh);
  if (meshLayers.length === 0) return 'This study has no layers with geometry to display.';
  const allowed = meshLayers.filter((l) => modeAllowsLayer(mode, l));
  if (allowed.length === 0) {
    switch (mode) {
      case 'muscular':
        return 'No MUSCULAR layer in this study. Muscle is not inferred from skin or bone — it needs MR or a segmentation source.';
      case 'skeletal':
        return 'No SKELETAL layer in this study.';
      case 'soft_tissue':
        return 'No SOFT_TISSUE layer in this study.';
      default:
        return 'Nothing to display in this mode.';
    }
  }
  return null;
}

function clamp01(x: number): number {
  return Number.isFinite(x) ? Math.min(1, Math.max(0, x)) : 1;
}
