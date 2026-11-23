import { useEffect, useRef, useState } from 'react';
import { api, isAbortError } from '../api/client';
import type { Job, RegistrationMethod, StudyManifest } from '../api/types';
import { parseRegistrationPoints } from '../core/registration';
import { fmtNum } from '../core/format';
import { describeError, openStudy } from '../store/actions';
import { useStudyStore } from '../store/studyStore';

function rms(value: unknown): string {
  const number = value && typeof value === 'object' ? (value as { rms_mm?: unknown }).rms_mm : undefined;
  return typeof number === 'number' ? `${fmtNum(number, 3)} mm` : 'not evaluated';
}

export function RegistrationPanel({ manifest }: { manifest: StudyManifest }) {
  const sources = manifest.sources.filter((s) => s.kind !== 'METADATA' &&
    manifest.layers.some((l) => l.source_ids.includes(s.id) && l.artifact));
  const [fixed, setFixed] = useState(sources[0]?.id ?? '');
  const [moving, setMoving] = useState(sources[1]?.id ?? '');
  const [method, setMethod] = useState<RegistrationMethod>('surface_icp');
  const [fixedChoice, setFixedChoice] = useState('');
  const [movingChoice, setMovingChoice] = useState('');
  const [points, setPoints] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const control = useRef<AbortController | null>(null);
  useEffect(() => () => control.current?.abort(), []);
  const fixedLayers = manifest.layers.filter((l) => l.source_ids.includes(fixed) && l.artifact);
  const movingLayers = manifest.layers.filter((l) => l.source_ids.includes(moving) && l.artifact);
  const fixedLayer = fixedLayers.find((l) => l.id === fixedChoice)?.id ?? fixedLayers[0]?.id;
  const movingLayer = movingLayers.find((l) => l.id === movingChoice)?.id ?? movingLayers[0]?.id;
  const intensity = [fixed, moving].every((id) => sources.find((s) => s.id === id)?.kind === 'VOLUME');
  const latest = manifest.registrations?.at(-1);

  async function run() {
    const controller = new AbortController();
    control.current = controller;
    setError(null);
    setBusy(true);
    setCancelling(false);
    setJob(null);
    const started = Date.now();
    try {
      const landmarks = parseRegistrationPoints(points, method === 'landmarks');
      const created = await api.createRegistration(manifest.study_id, {
        fixed_source_id: fixed, moving_source_id: moving, method, ...landmarks,
        ...(method === 'surface_icp' ? { fixed_layer_id: fixedLayer, moving_layer_id: movingLayer } : {}),
      }, { signal: controller.signal });
      const result = await api.waitForJob(created.job_id, {
        signal: controller.signal,
        onUpdate: (value) => {
          setJob(value);
          useStudyStore.getState().upsertJob({
            id: value.job_id, kind: 'registration', label: 'Multimodal registration',
            status: value.status, progress: value.progress, stage: value.stage, error: value.error, startedAt: started,
          });
        },
      });
      if (typeof result.result?.study_id !== 'string') throw new Error('Registration returned no derived study.');
      await openStudy(result.result.study_id, controller.signal);
    } catch (e) {
      if (!isAbortError(e)) setError(describeError(e));
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  async function cancel() {
    if (!job) return;
    try {
      setCancelling(true);
      await api.cancelJob(job.job_id);
    } catch (e) {
      setCancelling(false);
      setError(describeError(e));
    }
  }

  return <section className="panel dossier-section registration" data-testid="registration-panel">
    <h2>Multimodal registration</h2>
    <p className="muted">Align a moving source to a fixed source in LPS millimetres. The result opens as a new study; the parent remains available.</p>
    {latest && <div className="registration-result" data-testid="registration-result">
      <p><strong>ESTIMATED alignment</strong> · {latest.method}</p>
      <p>Fitted landmark FRE: {rms(latest.metrics.fre)} · Validation landmark TRE: {rms(latest.metrics.validation_tre)}</p>
      <details><summary>Transform and quality report</summary>
        <div className="table-wrap" tabIndex={0} role="region" aria-label="Registration transform">
          <table className="table" aria-label="Moving to fixed LPS transform"><tbody>
            {latest.matrix_moving_to_fixed_lps.map((row, i) => <tr key={i}>{row.map((v, j) => <td key={j}>{fmtNum(v, 5)}</td>)}</tr>)}
          </tbody></table>
        </div>
        <pre>{JSON.stringify(latest.metrics, null, 2)}</pre>
        <ul>{latest.warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul>
      </details>
      <button type="button" className="btn small ghost" data-testid="registration-parent"
        disabled={busy} onClick={() => void openStudy(latest.parent_study_id).catch((e) => setError(describeError(e)))}>
        Open parent study
      </button>
    </div>}
    {sources.length < 2 ? <p>Upload at least two imaging or surface sources together to register them.</p> : <>
      <div className="registration-fields">
        <label>Fixed source<select data-testid="registration-fixed" value={fixed} disabled={busy}
          onChange={(e) => { setFixed(e.target.value); setFixedChoice(''); }}>
          {sources.map((s) => <option key={s.id} value={s.id}>{s.filename}</option>)}
        </select></label>
        <label>Moving source<select data-testid="registration-moving" value={moving} disabled={busy}
          onChange={(e) => { setMoving(e.target.value); setMovingChoice(''); }}>
          {sources.map((s) => <option key={s.id} value={s.id}>{s.filename}</option>)}
        </select></label>
        <label>Method<select data-testid="registration-method" value={method} disabled={busy}
          onChange={(e) => setMethod(e.target.value as RegistrationMethod)}>
          <option value="surface_icp">Surface ICP (local alignment)</option>
          <option value="landmarks">Paired landmarks (rigid fit)</option>
          <option value="mutual_information" disabled={!intensity}>Intensity registration (CT / MR)</option>
        </select></label>
        {method === 'surface_icp' && <>
          <label>Fixed surface<select value={fixedLayer ?? ''} disabled={busy} onChange={(e) => setFixedChoice(e.target.value)}>
            {fixedLayers.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select></label>
          <label>Moving surface<select value={movingLayer ?? ''} disabled={busy} onChange={(e) => setMovingChoice(e.target.value)}>
            {movingLayers.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select></label>
        </>}
      </div>
      <details open={method === 'landmarks'}>
        <summary>Landmarks and independent validation points (LPS mm)</summary>
        <p className="small muted">Use corresponding anatomy in the same order. Optional validation points must be separate from fitted points. ICP needs a close initial pose and matching surfaces.</p>
        <textarea aria-label="Registration landmarks" data-testid="registration-landmarks" value={points}
          disabled={busy} rows={6} spellCheck={false} onChange={(e) => setPoints(e.target.value)}
          placeholder={'{"fixed":[[0,0,0],[10,0,0],[0,10,0]],"moving":[[2,0,0],[12,0,0],[2,10,0]]}'} />
      </details>
      <p className="small warn-text">An estimated alignment needs visual review. Low residuals do not establish anatomical or clinical accuracy.</p>
      <div className="registration-actions">
        <button type="button" className="btn primary" data-testid="registration-run" onClick={() => void run()}
          disabled={busy || fixed === moving || (method === 'mutual_information' && !intensity)}>
          {busy ? 'Registering…' : 'Create registered study'}
        </button>
        {busy && job && <button type="button" className="btn ghost" disabled={cancelling} onClick={() => void cancel()}>
          {cancelling ? 'Cancellation requested' : 'Cancel registration'}
        </button>}
      </div>
      {busy && <p role="status">{job?.stage ?? 'Submitting registration…'}</p>}
    </>}
    {error && <div className="alert error" role="alert" data-testid="registration-error">{error}</div>}
  </section>;
}
