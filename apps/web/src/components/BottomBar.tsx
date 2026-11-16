import { fmtNum, fmtVec } from '../core/format';
import { useStudyStore } from '../store/studyStore';

export function distanceMm(a: readonly number[], b: readonly number[]): number {
  return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
}

export function BottomBar() {
  const jobs = useStudyStore((s) => s.jobs);
  const clearFinished = useStudyStore((s) => s.clearFinishedJobs);
  const pts = useStudyStore((s) => s.measurePoints);
  const clearMeasure = useStudyStore((s) => s.clearMeasure);
  const pick = useStudyStore((s) => s.lastPick);

  return (
    <div className="bottombar" data-testid="bottom-bar">
      <div className="bb-jobs" aria-label="Jobs" data-testid="job-status">
        {jobs.length === 0 && <span className="muted small">No running jobs</span>}
        {jobs.map((j) => (
          <div key={j.id} className={`bb-job ${j.status}`} data-testid={`job-${j.id}`}>
            <span className="small">{j.label}</span>
            <span className="small muted">
              {j.status}
              {j.stage ? ` · ${j.stage}` : ''}
            </span>
            <div
              className="progress thin"
              role="progressbar"
              aria-label={`Progress of ${j.label}`}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(j.progress * 100)}
              data-testid="sim-job-progress"
            >
              <div className={`progress-fill${j.status === 'failed' || j.status === 'cancelled' ? ' failed' : ''}`} style={{ width: `${Math.round(j.progress * 100)}%` }} />
            </div>
            {j.error && <span className="small error-text">{j.error}</span>}
          </div>
        ))}
        {jobs.some((j) => j.status !== 'running' && j.status !== 'queued') && (
          <button type="button" className="btn small ghost" onClick={clearFinished}>
            Clear finished
          </button>
        )}
      </div>
      <div className="bb-measure" data-testid="measurement-readout" aria-live="polite">
        {pts.length === 0 && !pick && <span className="muted small">Measure: enable the tool, then click two surface points.</span>}
        {pts.map((p, i) => (
          <span key={i} className="small">
            P{i + 1} {fmtVec(p, 1)} mm LPS
          </span>
        ))}
        {pts.length === 2 && (
          <strong data-testid="measure-distance">Distance: {fmtNum(distanceMm(pts[0], pts[1]), 2)} mm</strong>
        )}
        {pts.length > 0 && (
          <button type="button" className="btn small ghost" onClick={clearMeasure}>
            Clear
          </button>
        )}
        {pick && pts.length === 0 && (
          <span className="small" data-testid="pick-readout">
            {pick.layerName} @ {fmtVec(pick.point, 1)} mm LPS
          </span>
        )}
      </div>
    </div>
  );
}
