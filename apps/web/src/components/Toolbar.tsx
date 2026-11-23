import { useRef, useState } from 'react';
import { AXIS_LABEL, type AnatomicalAxis } from '../core/lps';
import { download } from '../core/format';
import { modeAvailability, VIEW_MODES } from '../core/viewModes';
import { exportSession, importSessionText } from '../store/sessionIO';
import { axisRangeMm, useStudyStore } from '../store/studyStore';
import { captureViewports } from '../viewer/engineRegistry';

export function Toolbar() {
  const viewMode = useStudyStore((s) => s.viewMode);
  const setViewMode = useStudyStore((s) => s.setViewMode);
  const simulation = useStudyStore((s) => s.simulation);
  const deformed = useStudyStore((s) => s.deformedLayerIds);
  const layout = useStudyStore((s) => s.beforeAfterLayout);
  const setLayout = useStudyStore((s) => s.setBeforeAfterLayout);
  const clipping = useStudyStore((s) => s.clipping);
  const setClipping = useStudyStore((s) => s.setClipping);
  const setClipAxis = useStudyStore((s) => s.setClipAxis);
  const manifest = useStudyStore((s) => s.manifest);
  const requestFit = useStudyStore((s) => s.requestFit);
  const measureMode = useStudyStore((s) => s.measureMode);
  const setMeasureMode = useStudyStore((s) => s.setMeasureMode);
  const clearMeasure = useStudyStore((s) => s.clearMeasure);
  const importRef = useRef<HTMLInputElement>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const ctx = {
    hasSimulation: simulation !== null,
    hasEnsemble: (simulation?.ensemble?.n_samples ?? 0) > 0,
    deformedLayerIds: new Set(deformed),
  };
  const [lo, hi] = axisRangeMm(manifest, clipping.axis);

  const png = () => {
    const url = captureViewports();
    if (!url) {
      setMsg({ ok: false, text: 'Nothing to capture (no 3D viewport).' });
      return;
    }
    download(`fdt-view-${Date.now()}.png`, url);
  };

  const onImport = async (file: File | undefined) => {
    if (!file) return;
    const r = await importSessionText(await file.text());
    setMsg({ ok: r.ok, text: r.message });
  };

  return (
    <div className="toolbar" role="toolbar" aria-label="View controls">
      <div className="toolbar-row toolbar-main">
        <div className="modes-scroll">
          <div className="modes" role="group" aria-label="View mode">
            {VIEW_MODES.map((m) => {
              const av = modeAvailability(m.id, ctx);
              return (
                <button
                  key={m.id}
                  type="button"
                  className={`mode${viewMode === m.id ? ' active' : ''}`}
                  aria-pressed={viewMode === m.id}
                  disabled={!av.enabled}
                  title={av.enabled ? m.hint : (av.reason ?? m.hint)}
                  data-testid={`view-mode-${m.id}`}
                  onClick={() => setViewMode(m.id)}
                >
                  {m.label}
                </button>
              );
            })}
          </div>
        </div>
        <div className="tools" role="group" aria-label="View tools">
          <button type="button" className="btn small" onClick={requestFit} data-testid="fit-view" title="Fit camera to visible layers">
            Fit
          </button>
          <button
            type="button"
            className={`btn small${measureMode ? ' primary' : ''}`}
            aria-pressed={measureMode}
            data-testid="measure-toggle"
            onClick={() => {
              setMeasureMode(!measureMode);
              clearMeasure();
            }}
          >
            Measure
          </button>
          <button type="button" className="btn small" data-testid="export-png" onClick={png}>
            PNG
          </button>
          <button type="button" className="btn small" data-testid="export-session" onClick={() => exportSession()}>
            Export session
          </button>
          <button type="button" className="btn small" data-testid="import-session" onClick={() => importRef.current?.click()}>
            Import session
          </button>
          <input
            ref={importRef}
            type="file"
            accept="application/json,.json"
            hidden
            data-testid="import-session-input"
            aria-label="Import session file"
            onChange={(e) => {
              void onImport(e.target.files?.[0]);
              e.target.value = '';
            }}
          />
        </div>
      </div>

      {viewMode === 'cross_section' && (
        <div className="toolbar-row sub" data-testid="clip-controls">
          <label className="inline">
            <span>Plane</span>
            <select data-testid="clip-axis" value={clipping.axis} onChange={(e) => setClipAxis(e.target.value as AnatomicalAxis)}>
              {(Object.keys(AXIS_LABEL) as AnatomicalAxis[]).map((a) => (
                <option key={a} value={a}>
                  {AXIS_LABEL[a]}
                </option>
              ))}
            </select>
          </label>
          <label className="inline grow clip-position-control">
            <span>Position</span>
            <input
              type="range"
              min={Math.floor(lo)}
              max={Math.ceil(hi)}
              step={0.5}
              value={clipping.position_mm}
              data-testid="clip-position"
              aria-label="Clipping plane position in millimetres"
              onChange={(e) => setClipping({ position_mm: Number(e.target.value) })}
            />
            <output data-testid="clip-position-value">{clipping.position_mm.toFixed(1)} mm</output>
          </label>
          <label className="inline">
            <input type="checkbox" checked={clipping.flip} onChange={(e) => setClipping({ flip: e.target.checked })} />
            <span>Flip side</span>
          </label>
        </div>
      )}
      {viewMode === 'before_after' && (
        <div className="toolbar-row sub">
          <div className="seg" role="group" aria-label="Before/After layout">
            <button type="button" className={`mode${layout === 'side_by_side' ? ' active' : ''}`} aria-pressed={layout === 'side_by_side'} data-testid="ba-side" onClick={() => setLayout('side_by_side')}>
              Side by side
            </button>
            <button type="button" className={`mode${layout === 'overlay' ? ' active' : ''}`} aria-pressed={layout === 'overlay'} data-testid="ba-overlay" onClick={() => setLayout('overlay')}>
              Overlay
            </button>
          </div>
          <span className="muted small">Overlay: original shown as a faint ghost under the simulated result.</span>
        </div>
      )}
      {msg && (
        <div className={`toolbar-msg ${msg.ok ? 'ok' : 'err'}`} role={msg.ok ? 'status' : 'alert'} data-testid="toolbar-message">
          {msg.text}{' '}
          <button type="button" className="icon-btn" aria-label="Dismiss message" onClick={() => setMsg(null)}>
            ×
          </button>
        </div>
      )}
    </div>
  );
}
