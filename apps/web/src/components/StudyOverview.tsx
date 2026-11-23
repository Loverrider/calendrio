import type { Layer, QCIssue, Severity } from '../api/types';
import { CLASS_LABEL, CLASS_ORDER } from '../core/colors';
import { fmtDate, fmtNum, fmtVec, formatBytes, shortSha } from '../core/format';
import { closeStudy } from '../store/actions';
import { useStudyStore } from '../store/studyStore';
import { RegistrationPanel } from './RegistrationPanel';
import { StatusBadge } from './StatusBadge';

const SEVERITIES: Severity[] = ['ERROR', 'WARNING', 'INFO'];

export function groupLayersByClass(layers: readonly Layer[]): Array<[string, Layer[]]> {
  return CLASS_ORDER.map((c) => [c, layers.filter((l) => l.anatomical_class === c)] as [string, Layer[]]).filter(([, ls]) => ls.length > 0);
}

export function StudyOverview() {
  const m = useStudyStore((s) => s.manifest);
  const setScreen = useStudyStore((s) => s.setScreen);
  if (!m) return <main id="main" tabIndex={-1} className="page"><p className="empty">No study loaded.</p></main>;

  const issues = m.qc.issues;
  const bySeverity = (sev: Severity): QCIssue[] => issues.filter((i) => i.severity === sev);
  const srcName = (id: string | null) => m.sources.find((s) => s.id === id)?.filename;
  const layerName = (id: string | null) => m.layers.find((l) => l.id === id)?.name;

  return (
    <main id="main" tabIndex={-1} className="page overview" data-testid="study-overview">
      <header className="overview-header page-head" data-enter>
        <div className="overview-heading">
          <h1>Study overview</h1>
          <div className="overview-actions">
            <button type="button" className="btn ghost" onClick={closeStudy}>
              Close study
            </button>
            <button type="button" className="btn primary" data-testid="open-workspace" onClick={() => setScreen('workspace')}>
              Open workspace <span aria-hidden="true">↗</span>
            </button>
          </div>
        </div>
        <dl className="study-metadata">
          <div><dt>Study ID</dt><dd><code>{m.study_id}</code></dd></div>
          <div><dt>Created</dt><dd><time dateTime={m.created_at}>{fmtDate(m.created_at)}</time></dd></div>
          <div><dt>Schema</dt><dd>{m.schema_version}</dd></div>
          <div><dt>Engine</dt><dd>{m.engine_version}</dd></div>
        </dl>
      </header>

      <section className="panel dossier-section">
        <h2>Sources <span>({m.sources.length})</span></h2>
        {m.sources.length === 0 ? (
          <p className="empty">No sources recorded.</p>
        ) : (
          <div className="table-wrap" tabIndex={0} role="region" aria-label="Study sources">
            <table className="table" data-testid="source-table">
              <thead>
                <tr>
                  <th>Filename</th>
                  <th>Format</th>
                  <th>Modality</th>
                  <th>Kind</th>
                  <th>Size</th>
                  <th>Shape (z,y,x)</th>
                  <th>Spacing mm (x,y,z)</th>
                  <th>Anisotropy</th>
                  <th>SHA-256</th>
                </tr>
              </thead>
              <tbody>
                {m.sources.map((s) => (
                  <tr key={s.id} data-testid={`source-row-${s.id}`}>
                    <td title={s.filename}>
                      {s.filename}
                      {s.warnings.length > 0 && <div className="small warn-text">{s.warnings.join(' · ')}</div>}
                    </td>
                    <td>{s.format}</td>
                    <td>{s.modality ?? '—'}</td>
                    <td>{s.kind}</td>
                    <td>{formatBytes(s.size_bytes)}</td>
                    <td>{s.geometry ? s.geometry.shape_zyx.join(' × ') : '—'}</td>
                    <td>{s.geometry ? fmtVec(s.geometry.spacing_mm, 3) : '—'}</td>
                    <td>
                      {s.geometry ? (
                        <span className={s.geometry.anisotropy_ratio > 2 ? 'warn-text' : ''}>{fmtNum(s.geometry.anisotropy_ratio, 2)}</span>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td>
                      <code title={s.sha256}>{shortSha(s.sha256)}</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <RegistrationPanel key={m.study_id} manifest={m} />

      <section className="panel dossier-section">
        <h2>Layers <span>({m.layers.length})</span></h2>
        {m.layers.length === 0 && <p className="empty">No layers were reconstructed from the provided sources.</p>}
        {groupLayersByClass(m.layers).map(([cls, ls]) => (
          <div key={cls} className="layer-group">
            <h3>{CLASS_LABEL[cls as keyof typeof CLASS_LABEL]}</h3>
            <div className="table-wrap" tabIndex={0} role="region" aria-label={`${CLASS_LABEL[cls as keyof typeof CLASS_LABEL]} layer data`}>
              <table className="table">
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Structure</th>
                    <th>Status</th>
                    <th>Representation</th>
                    <th>Acquisition</th>
                    <th>Resolution mm</th>
                    <th>Geometry</th>
                  </tr>
                </thead>
                <tbody>
                  {ls.map((l) => (
                    <tr key={l.id} className={l.data_status === 'MISSING' ? 'row-missing' : ''} data-testid={`overview-layer-${l.id}`}>
                      <td>{l.name}</td>
                      <td>{l.structure}</td>
                      <td>
                        <StatusBadge status={l.data_status} />
                      </td>
                      <td>{l.representation}</td>
                      <td>{l.data_status === 'MISSING' ? <em>no data</em> : l.acquisition_method}</td>
                      <td>{l.resolution_mm ? fmtVec(l.resolution_mm, 2) : '—'}</td>
                      <td>{l.geometry_stats ? `${l.geometry_stats.n_vertices.toLocaleString()} v / ${l.geometry_stats.n_faces.toLocaleString()} f` : l.data_status === 'MISSING' ? 'no data' : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </section>

      <section className="panel dossier-section">
        <h2>Quality control <span>({issues.length})</span></h2>
        {issues.length === 0 && <p className="empty" data-testid="qc-empty">No QC issues reported.</p>}
        {SEVERITIES.map((sev) => {
          const list = bySeverity(sev);
          if (list.length === 0) return null;
          return (
            <div key={sev} className="qc-group" data-testid={`qc-group-${sev}`}>
              <h3>
                <span className={`sev sev-${sev.toLowerCase()}`}>{sev}</span> {list.length}
              </h3>
              <ul className="qc-list">
                {list.map((i, k) => (
                  <li key={k}>
                    <code className="qc-code">{i.code}</code> {i.message}
                    {(i.source_id || i.layer_id) && (
                      <span className="muted small">
                        {' '}
                        — {i.source_id ? `source: ${srcName(i.source_id) ?? i.source_id}` : ''}
                        {i.layer_id ? ` layer: ${layerName(i.layer_id) ?? i.layer_id}` : ''}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </section>
    </main>
  );
}
