import { CLASS_LABEL, layerColor } from '../core/colors';
import { hasMesh } from '../core/viewModes';
import { useStudyStore } from '../store/studyStore';
import { StatusBadge } from './StatusBadge';
import { groupLayersByClass } from './StudyOverview';

export function LayerPanel() {
  const manifest = useStudyStore((s) => s.manifest);
  const layerUi = useStudyStore((s) => s.layerUi);
  const soloId = useStudyStore((s) => s.soloId);
  const selected = useStudyStore((s) => s.selectedLayerId);
  const meshStatus = useStudyStore((s) => s.meshStatus);
  const setVisible = useStudyStore((s) => s.setLayerVisible);
  const setOpacity = useStudyStore((s) => s.setLayerOpacity);
  const toggleSolo = useStudyStore((s) => s.toggleSolo);
  const openDrawer = useStudyStore((s) => s.openDrawer);

  if (!manifest) return null;
  if (manifest.layers.length === 0) return <p className="empty" data-testid="layers-empty">This study has no layers.</p>;

  return (
    <div className="layer-panel" data-testid="layer-panel">
      {groupLayersByClass(manifest.layers).map(([cls, layers]) => (
        <section key={cls} aria-label={`${CLASS_LABEL[cls as keyof typeof CLASS_LABEL]} layers`}>
          <h3 className="group-title">{CLASS_LABEL[cls as keyof typeof CLASS_LABEL]}</h3>
          {layers.map((l) => {
            const missing = l.data_status === 'MISSING' || !hasMesh(l);
            const ui = layerUi[l.id] ?? { visible: !missing, opacity: 1 };
            const st = meshStatus[`o:${l.id}`];
            const solo = soloId === l.id;
            return (
              <div
                key={l.id}
                className={`layer-row${missing ? ' missing' : ''}${selected === l.id ? ' selected' : ''}${solo ? ' solo' : ''}`}
                data-testid={`layer-row-${l.id}`}
                data-status={l.data_status}
              >
                <div className="layer-line">
                  <label className="layer-visibility">
                    <input
                      type="checkbox"
                      data-testid={`layer-visible-${l.id}`}
                      aria-label={`Show ${l.name}`}
                      checked={ui.visible && !missing}
                      disabled={missing}
                      onChange={(e) => setVisible(l.id, e.target.checked)}
                    />
                  </label>
                  <span
                    className="swatch"
                    style={{ background: missing ? 'transparent' : layerColor(l) }}
                    title={missing ? 'No geometry' : 'Display colour'}
                    aria-hidden="true"
                  />
                  <button type="button" className="layer-name" id={`layer-details-${l.id}`} data-testid={`layer-details-${l.id}`} onClick={() => openDrawer(l.id)} title="Open details">
                    <span>{l.name}</span><span className="layer-details-arrow" aria-hidden="true">↗</span>
                  </button>
                  <StatusBadge status={l.data_status} />
                </div>
                {missing ? (
                  <div className="layer-sub muted">no data</div>
                ) : (
                  <div className="layer-line sub">
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.05}
                      value={ui.opacity}
                      aria-label={`Opacity of ${l.name}`}
                      data-testid={`layer-opacity-${l.id}`}
                      onChange={(e) => setOpacity(l.id, Number(e.target.value))}
                    />
                    <span className="small muted opacity-val">{Math.round(ui.opacity * 100)}%</span>
                    <button
                      type="button"
                      className={`chip${solo ? ' on' : ''}`}
                      aria-pressed={solo}
                      data-testid={`layer-solo-${l.id}`}
                      title="Isolate this layer"
                      onClick={() => toggleSolo(l.id)}
                    >
                      Solo
                    </button>
                  </div>
                )}
                {st?.state === 'loading' && <div className="small muted">Loading mesh…</div>}
                {st?.state === 'error' && (
                  <div className="small error-text" role="alert">
                    Mesh failed: {st.error}
                  </div>
                )}
              </div>
            );
          })}
        </section>
      ))}
    </div>
  );
}
