import { fmtNum } from '../core/format';
import { useStudyStore } from '../store/studyStore';

export function ResultCard() {
  const sim = useStudyStore((s) => s.simulation);
  if (!sim) {
    return (
      <p className="empty result-empty" data-testid="no-simulation">
        No simulation yet. Results appear here after a run.
      </p>
    );
  }
  const { solver, quality, displacement_stats_mm: disp } = sim;
  const badInverted = quality.inverted_elements_after > 0;
  return (
    <section className="result-card" data-testid="simulation-result" aria-label="Simulation result">
      {/* Non-dismissible by design: no close button, always rendered with a result. */}
      <div className="estimated-banner" data-testid="estimated-banner" role="note">
        ESTIMATED — not clinically validated
      </div>
      <h3>Result</h3>
      {sim.status === 'failed' && <div className="alert error">Simulation status: failed</div>}
      {sim.warnings.length > 0 && (
        <ul className="warnings" data-testid="simulation-warnings" role="alert">
          {sim.warnings.map((w, i) => (
            <li key={i}>{w}</li>
          ))}
        </ul>
      )}
      <dl className="result-displacement">
        <dt>Displacement max / mean / p95</dt>
        <dd data-testid="result-displacement">
          {fmtNum(disp.max)} / {fmtNum(disp.mean)} / {fmtNum(disp.p95)} mm
        </dd>
      </dl>
      <dl className="kv">
        <dt>Converged</dt>
        <dd className={solver.converged ? 'ok-text' : 'error-text'} data-testid="result-converged">
          {solver.converged ? 'yes' : 'NO'}
        </dd>
        <dt>Iterations</dt>
        <dd>{solver.iterations}</dd>
        <dt>Final residual</dt>
        <dd>{fmtNum(solver.final_residual, 2)}</dd>
        <dt>Nodes / tets</dt>
        <dd>
          {solver.n_nodes.toLocaleString()} / {solver.n_tets.toLocaleString()}
        </dd>
        <dt>Inverted elements</dt>
        <dd className={badInverted ? 'error-text' : ''}>
          {quality.inverted_elements_before} before → {quality.inverted_elements_after} after
        </dd>
        <dt>Min detJ (after)</dt>
        <dd>{fmtNum(quality.min_detJ_after, 3)}</dd>
        <dt>Min scaled Jacobian (before)</dt>
        <dd>{fmtNum(quality.min_scaled_jacobian_before, 3)}</dd>
        <dt>Wall time</dt>
        <dd>{fmtNum(solver.wall_time_s, 1)} s</dd>
        <dt>Ensemble</dt>
        <dd>
          {sim.ensemble && sim.ensemble.n_samples > 0
            ? `${sim.ensemble.n_samples} samples, max std ${fmtNum(sim.ensemble.max_std_mm)} mm`
            : 'none'}
        </dd>
        <dt>Material model</dt>
        <dd>{sim.material_model}</dd>
      </dl>
      <h4>Materials</h4>
      <ul className="materials" data-testid="materials-list">
        {sim.materials.map((m) => (
          <li key={m.label}>
            <strong>{m.label}</strong> — {m.model} <code>{JSON.stringify(m.params)}</code>
            <div className="small">
              {m.basis === 'LITERATURE' ? (
                <span className="warn-text">LITERATURE — not patient-specific</span>
              ) : !m.patient_specific ? (
                <span className="warn-text">{m.basis} — not patient-specific</span>
              ) : (
                <span>{m.basis}</span>
              )}
              <span className="muted"> · {m.reference}</span>
            </div>
          </li>
        ))}
      </ul>
      <div className="small muted">
        Simulation {sim.simulation_id.slice(0, 8)} · engine {sim.engine_version} · data status {sim.data_status}
      </div>
    </section>
  );
}
