import { useCallback, useEffect, useRef } from 'react';
import { fmtDate, fmtNum, fmtVec, shortSha } from '../core/format';
import { useStudyStore } from '../store/studyStore';
import { StatusBadge } from './StatusBadge';

export function LayerDrawer() {
  const id = useStudyStore((s) => s.drawerLayerId);
  const manifest = useStudyStore((s) => s.manifest);
  const close = useStudyStore((s) => s.openDrawer);
  const ref = useRef<HTMLElement>(null);
  const layer = manifest?.layers.find((l) => l.id === id);
  const dismiss = useCallback(() => {
    close(null);
    document.getElementById(`layer-details-${id}`)?.focus();
  }, [close, id]);

  useEffect(() => {
    if (!layer) return;
    ref.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') dismiss();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [layer, dismiss]);

  if (!layer || !manifest) return null;
  const g = layer.geometry_stats;
  const bp = layer.biomechanical_properties;
  const sources = layer.source_ids.map((sid) => manifest.sources.find((s) => s.id === sid));

  return (
    <aside className="drawer" ref={ref} tabIndex={-1} role="dialog" aria-label={`Details of ${layer.name}`} data-testid="layer-drawer">
      <div className="row drawer-head">
        <h2>{layer.name}</h2>
        <span className="spacer" />
        <button type="button" className="icon-btn" aria-label="Close details" onClick={dismiss}>
          ×
        </button>
      </div>
      <div className="row wrap">
        <StatusBadge status={layer.data_status} />
        <span className="chip static">{layer.anatomical_class}</span>
        <span className="chip static">{layer.structure}</span>
      </div>
      {layer.data_status === 'MISSING' && <div className="alert">No data for this structure. Nothing is inferred or invented.</div>}

      <dl className="kv">
        <dt>Representation</dt>
        <dd>{layer.representation}</dd>
        <dt>Acquisition</dt>
        <dd>{layer.acquisition_method}</dd>
        <dt>Resolution (mm)</dt>
        <dd>{layer.resolution_mm ? fmtVec(layer.resolution_mm, 3) : '—'}</dd>
        <dt>Artifact</dt>
        <dd>{layer.artifact ?? 'none'}</dd>
      </dl>

      <h3>Uncertainty</h3>
      {layer.uncertainty ? (
        <p>
          {layer.uncertainty.kind}: <strong>{fmtNum(layer.uncertainty.value_mm, 2)} mm</strong>
          <span className="muted small"> — {layer.uncertainty.basis}</span>
        </p>
      ) : (
        <p className="muted">Not reported.</p>
      )}

      <h3>Geometry</h3>
      {g ? (
        <dl className="kv">
          <dt>Vertices / faces</dt>
          <dd>
            {g.n_vertices.toLocaleString()} / {g.n_faces.toLocaleString()}
          </dd>
          <dt>BBox min (LPS mm)</dt>
          <dd>{fmtVec(g.bbox_min_mm, 1)}</dd>
          <dt>BBox max (LPS mm)</dt>
          <dd>{fmtVec(g.bbox_max_mm, 1)}</dd>
          <dt>Surface area</dt>
          <dd>{fmtNum(g.surface_area_mm2, 1)} mm²</dd>
          <dt>Volume</dt>
          <dd>{g.volume_mm3 === null ? 'n/a (not watertight)' : `${fmtNum(g.volume_mm3, 1)} mm³`}</dd>
          <dt>Watertight</dt>
          <dd>{g.watertight ? 'yes' : 'no'}</dd>
        </dl>
      ) : (
        <p className="muted">no data</p>
      )}

      <h3>Biomechanical properties</h3>
      {bp ? (
        <div>
          <dl className="kv">
            <dt>Model</dt>
            <dd>{bp.model}</dd>
            <dt>Basis</dt>
            <dd>
              {bp.basis}
              {!bp.patient_specific && <span className="warn-text"> — not patient-specific</span>}
            </dd>
            <dt>Reference</dt>
            <dd>{bp.reference}</dd>
            <dt>Parameters</dt>
            <dd>
              <code>{JSON.stringify(bp.params)}</code>
            </dd>
          </dl>
        </div>
      ) : (
        <p className="muted">None assigned.</p>
      )}

      <h3>Provenance ({layer.provenance.length} steps)</h3>
      {sources.length > 0 && (
        <p className="small muted">
          Sources: {sources.map((s, i) => (s ? s.filename : layer.source_ids[i])).join(', ')}
        </p>
      )}
      <ol className="prov" data-testid="provenance-list">
        {layer.provenance.map((p, i) => (
          <li key={i}>
            <div>
              <strong>{p.step}</strong> <span className="muted small">{p.engine} {p.engine_version}</span>
            </div>
            <div className="small muted">{fmtDate(p.timestamp)}</div>
            {Object.keys(p.params).length > 0 && <code className="small block">{JSON.stringify(p.params)}</code>}
            {p.input_sha256.length > 0 && (
              <div className="small muted">
                inputs: {p.input_sha256.map((h) => shortSha(h)).join(', ')}
              </div>
            )}
          </li>
        ))}
        {layer.provenance.length === 0 && <li className="muted">No provenance recorded.</li>}
      </ol>
      {layer.notes.length > 0 && (
        <>
          <h3>Notes</h3>
          <ul>
            {layer.notes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </>
      )}
    </aside>
  );
}
