import { beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import type { DataStatus, Layer, StudyManifest } from '../api/types';
import { useStudyStore } from '../store/studyStore';
import { LayerPanel } from './LayerPanel';

function layer(id: string, status: DataStatus, cls: Layer['anatomical_class'], over: Partial<Layer> = {}): Layer {
  const missing = status === 'MISSING';
  return {
    id, name: `Layer ${id}`, structure: id, anatomical_class: cls, data_status: status,
    representation: missing ? 'NONE' : 'SURFACE_MESH', acquisition_method: 'CT', source_ids: [], resolution_mm: null,
    transform: [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
    provenance: [], biomechanical_properties: null, uncertainty: null, adjacent_layer_ids: [],
    geometry_stats: null, artifact: missing ? null : `layers/${id}.glb`, notes: [], ...over,
  };
}

const manifest: StudyManifest = {
  schema_version: '0.1', engine_version: '0.1.0', study_id: 's', created_at: '2024-01-01T00:00:00Z', sources: [],
  layers: [
    layer('a', 'MEASURED', 'SOFT_TISSUE'),
    layer('b', 'SEGMENTED', 'SKELETAL'),
    layer('c', 'ESTIMATED', 'CARTILAGINOUS'),
    layer('d', 'MISSING', 'MUSCULAR'),
  ],
  qc: { issues: [] }, simulations: [],
};

describe('LayerPanel', () => {
  beforeEach(() => {
    useStudyStore.getState().closeStudy();
    useStudyStore.getState().loadStudy(manifest);
  });

  it('renders one row per layer with the right status badge, including MISSING', () => {
    render(<LayerPanel />);
    for (const [id, status] of [['a', 'MEASURED'], ['b', 'SEGMENTED'], ['c', 'ESTIMATED'], ['d', 'MISSING']] as const) {
      const row = screen.getByTestId(`layer-row-${id}`);
      const badge = within(row).getByTestId('status-badge');
      expect(badge).toHaveTextContent(status);
      expect(badge).toHaveAttribute('data-status', status);
      expect(badge.className).toContain(`badge-${status.toLowerCase()}`);
    }
  });

  it('greys MISSING rows, says "no data" and disables their controls', () => {
    render(<LayerPanel />);
    const row = screen.getByTestId('layer-row-d');
    expect(row.className).toContain('missing');
    expect(within(row).getByText('no data')).toBeInTheDocument();
    expect(screen.getByTestId('layer-visible-d')).toBeDisabled();
    expect(screen.queryByTestId('layer-opacity-d')).toBeNull();
  });

  it('toggles visibility, opacity and solo through the store', () => {
    render(<LayerPanel />);
    fireEvent.click(screen.getByTestId('layer-visible-b'));
    expect(useStudyStore.getState().layerUi.b.visible).toBe(false);
    fireEvent.change(screen.getByTestId('layer-opacity-a'), { target: { value: '0.5' } });
    expect(useStudyStore.getState().layerUi.a.opacity).toBe(0.5);
    fireEvent.click(screen.getByTestId('layer-solo-a'));
    expect(useStudyStore.getState().soloId).toBe('a');
    expect(screen.getByTestId('layer-solo-a')).toHaveAttribute('aria-pressed', 'true');
  });

  it('groups layers by anatomical class and opens the details drawer on click', () => {
    render(<LayerPanel />);
    expect(screen.getByRole('heading', { name: 'Skeletal' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Muscular' })).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('layer-details-b'));
    expect(useStudyStore.getState().drawerLayerId).toBe('b');
  });
});
