import { useCallback, useEffect, useState } from 'react';
import { api, isAbortError } from '../api/client';
import type { Vec3 } from '../api/types';
import { PROCEDURE_FAMILIES, toRequest, validateProcedure } from '../core/procedure';
import { describeError } from '../store/actions';
import { cancelSimulationJob, runSimulation } from '../store/simulationRunner';
import { DEFAULT_PROCEDURE_PARAMS, useStudyStore } from '../store/studyStore';
import { NumField } from './NumField';
import { ResultCard } from './ResultCard';

function VecFields({
  label,
  unit,
  value,
  onChange,
  names,
  testId,
  step,
}: {
  label: string;
  unit: string;
  value: Vec3;
  onChange: (v: Vec3) => void;
  names: [string, string, string];
  testId: string;
  step?: number;
}) {
  return (
    <fieldset className="fieldset">
      <legend>
        {label} <span className="muted">({unit})</span>
      </legend>
      <div className="grid3">
        {[0, 1, 2].map((i) => (
          <NumField
            key={i}
            label={names[i]}
            value={value[i]}
            step={step}
            testId={`${testId}-${names[i]}`}
            onChange={(n) => {
              const v: Vec3 = [...value] as Vec3;
              v[i] = n;
              onChange(v);
            }}
          />
        ))}
      </div>
    </fieldset>
  );
}

export function ProcedurePanel({ onPickPlane }: { onPickPlane?: () => void }) {
  const studyId = useStudyStore((s) => s.manifest?.study_id ?? null);
  const defaults = useStudyStore((s) => s.defaults);
  const form = useStudyStore((s) => s.procedure);
  const jobs = useStudyStore((s) => s.jobs);
  const pickMode = useStudyStore((s) => s.pickPlaneMode);
  const setPickMode = useStudyStore((s) => s.setPickPlaneMode);
  const patchPlan = useStudyStore((s) => s.patchPlan);
  const patchProcedure = useStudyStore((s) => s.patchProcedure);
  const [runError, setRunError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const loadDefaults = useCallback(
    async (signal?: AbortSignal) => {
      if (!studyId) return;
      const st = useStudyStore.getState();
      st.setDefaults({ state: 'loading' });
      try {
        const d = await api.getGenioplastyDefaults(studyId, { signal });
        const s2 = useStudyStore.getState();
        s2.setDefaults({ state: 'ready', defaults: d });
        if (d.available && d.plan && !s2.procedure) s2.setProcedure({ plan: d.plan, ...DEFAULT_PROCEDURE_PARAMS });
      } catch (e) {
        if (isAbortError(e)) return;
        useStudyStore.getState().setDefaults({ state: 'error', message: describeError(e) });
      }
    },
    [studyId],
  );

  useEffect(() => {
    const c = new AbortController();
    void loadDefaults(c.signal);
    return () => c.abort();
  }, [loadDefaults]);

  const running = submitting || jobs.some((j) => j.kind === 'simulation' && (j.status === 'queued' || j.status === 'running'));
  const errors = form ? validateProcedure(form) : [];
  const d = defaults.state === 'ready' ? defaults.defaults : null;
  const usable = !!d && d.available && !!form;

  const run = async () => {
    if (!studyId || !form || errors.length > 0 || running) return;
    setRunError(null);
    setSubmitting(true);
    const out = await runSimulation(studyId, toRequest(form));
    setSubmitting(false);
    if (!out.ok) setRunError(out.error ?? 'Simulation failed');
  };

  const activeJob = jobs.find((j) => j.kind === 'simulation' && (j.status === 'queued' || j.status === 'running'));

  return (
    <div className="procedure-panel" data-testid="procedure-panel">
      <div className="procedure-families">
        {PROCEDURE_FAMILIES.filter((f) => f.implemented).map((f) => (
          <button key={f.id} type="button" className="family active" aria-current="true" data-testid={`family-${f.id}`}>
            {f.label}
          </button>
        ))}
        <details className="other-families">
          <summary>Other procedures</summary>
          <ul className="families" aria-label="Other procedure families">
            {PROCEDURE_FAMILIES.filter((f) => !f.implemented).map((f) => (
              <li key={f.id}>
                <button type="button" className="family" disabled data-testid={`family-${f.id}`}>
                  <span>{f.label}</span>
                  <span className="small">not implemented</span>
                </button>
              </li>
            ))}
          </ul>
        </details>
      </div>

      <h3>Genioplasty plan</h3>
      {defaults.state === 'loading' && <p className="muted">Loading defaults…</p>}
      {defaults.state === 'error' && (
        <div className="alert error" role="alert">
          Could not load defaults: {defaults.message}{' '}
          <button type="button" className="btn small" onClick={() => void loadDefaults()}>
            Retry
          </button>
        </div>
      )}
      {d && (
        <div className={`alert ${d.available ? 'warn' : 'error'}`} data-testid="defaults-banner" role="status">
          {d.available ? (
            <>
              <strong>Default plan: heuristic, unreviewed</strong>
              <div className="small">
                Basis <code>{d.basis}</code>. Derived by a heuristic from the segmented anatomy; a clinician must review every value.
              </div>
            </>
          ) : (
            <>
              <strong>Genioplasty not available for this study.</strong>
              <div className="small">{d.reason ?? 'No reason provided by the server.'}</div>
            </>
          )}
        </div>
      )}

      {usable && form && (
        <form
          className="proc-form"
          onSubmit={(e) => {
            e.preventDefault();
            void run();
          }}
        >
          <VecFields label="Translation" unit="mm" names={['x', 'y', 'z']} testId="plan-translation" value={form.plan.translation_mm} onChange={(v) => patchPlan({ translation_mm: v })} />
          <VecFields label="Rotation" unit="deg" names={['rx', 'ry', 'rz']} testId="plan-rotation" value={form.plan.rotation_deg} onChange={(v) => patchPlan({ rotation_deg: v })} step={0.5} />
          <VecFields label="Osteotomy plane point (LPS)" unit="mm" names={['x', 'y', 'z']} testId="plan-point" value={form.plan.plane_point_mm} onChange={(v) => patchPlan({ plane_point_mm: v })} />
          <button
            type="button"
            className={`btn${pickMode ? ' primary' : ''}`}
            aria-pressed={pickMode}
            data-testid="pick-plane"
            onClick={() => {
              setPickMode(!pickMode);
              if (!pickMode) onPickPlane?.();
            }}
          >
            {pickMode ? 'Click on the bone… (cancel)' : 'Pick plane point on bone'}
          </button>
          <VecFields label="Osteotomy plane normal" unit="unit vector, LPS" names={['x', 'y', 'z']} testId="plan-normal" value={form.plan.plane_normal} onChange={(v) => patchPlan({ plane_normal: v })} step={0.05} />
          <div className="grid2">
            <NumField label="ROI radius" unit="mm" value={form.plan.roi_radius_mm} min={0.1} step={1} testId="plan-roi" onChange={(n) => patchPlan({ roi_radius_mm: n })} />
            <NumField label="Target edge" unit="mm" value={form.target_edge_mm} min={0.1} step={0.5} testId="plan-edge" onChange={(n) => patchProcedure({ target_edge_mm: n })} />
          </div>
          <div className="grid2">
            <label className="field">
              <span className="field-label">Material model</span>
              <select value={form.material_model} data-testid="plan-material" onChange={(e) => patchProcedure({ material_model: e.target.value === 'linear' ? 'linear' : 'neo_hookean' })}>
                <option value="linear">linear</option>
                <option value="neo_hookean">neo_hookean</option>
              </select>
            </label>
            <NumField label="Ensemble samples" unit="0–32" value={form.ensemble_samples} min={0} max={32} step={1} testId="plan-ensemble" onChange={(n) => patchProcedure({ ensemble_samples: n })} />
          </div>
          {errors.length > 0 && (
            <ul className="alert error small" role="alert" data-testid="plan-errors">
              {errors.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          )}
          <div className="row procedure-actions">
            <button type="submit" className="btn primary grow" data-testid="run-simulation" disabled={running || errors.length > 0}>
              {running ? 'Running…' : 'Run simulation'}
            </button>
            {d?.plan && (
              <button
                type="button"
                className="btn ghost"
                disabled={running}
                onClick={() => d.plan && patchPlan({ ...d.plan })}
                title="Restore the server-provided heuristic plan"
              >
                Reset plan
              </button>
            )}
          </div>
          {activeJob && (
            <button type="button" className="btn small" onClick={() => void cancelSimulationJob(activeJob.id)}>
              Cancel job
            </button>
          )}
        </form>
      )}
      {runError && (
        <div className="alert error" role="alert" data-testid="run-error">
          {runError}
        </div>
      )}
      <ResultCard />
    </div>
  );
}
