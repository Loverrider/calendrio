import { api } from '../api/client';
import type { SimulationRequest } from '../api/types';
import { JobFailedError } from '../api/client';
import { loadDeformedMeshes, meshRegistry } from '../viewer/meshRegistry';
import { describeError, isAbortError, setSimulationAbort } from './actions';
import { useStudyStore } from './studyStore';

const hooks = () => {
  const st = useStudyStore.getState();
  return { setStatus: st.setMeshStatus, bump: st.bumpMeshVersion };
};

/** Load a finished simulation (summary + deformed meshes) into the viewer state. */
export async function loadSimulationResult(studyId: string, simulationId: string, signal: AbortSignal): Promise<void> {
  const summary = await api.getSimulation(studyId, simulationId, { signal });
  const st = useStudyStore.getState();
  const ok = await loadDeformedMeshes(studyId, summary, hooks(), signal);
  if (signal.aborted) return;
  st.setSimulation(summary);
  st.setDeformedMeshes(ok, meshRegistry.ranges());
  if (summary.status === 'succeeded' && ok.length > 0 && st.viewMode === 'anatomical') st.setViewMode('displacement');
}

export interface RunOutcome {
  ok: boolean;
  error?: string;
}

/** POST /simulations, poll the job, then load the SimulationSummary and deformed meshes. */
export async function runSimulation(studyId: string, body: SimulationRequest): Promise<RunOutcome> {
  const ctrl = new AbortController();
  setSimulationAbort(ctrl);
  const st = useStudyStore.getState();
  let jobId = '';
  try {
    const created = await api.createSimulation(studyId, body, { signal: ctrl.signal });
    jobId = created.job_id;
    st.upsertJob({
      id: jobId,
      kind: 'simulation',
      label: `Genioplasty simulation ${created.simulation_id.slice(0, 8)}`,
      status: 'queued',
      progress: 0,
      stage: 'Submitted',
      error: null,
      startedAt: Date.now(),
    });
    await api.waitForJob(jobId, {
      signal: ctrl.signal,
      onUpdate: (j) =>
        useStudyStore.getState().upsertJob({ id: jobId, status: j.status, progress: j.progress, stage: j.stage, error: j.error }),
    });
    await loadSimulationResult(studyId, created.simulation_id, ctrl.signal);
    return { ok: true };
  } catch (e) {
    if (isAbortError(e)) return { ok: false, error: 'Cancelled' };
    const msg = e instanceof JobFailedError ? `Simulation ${e.job.status}: ${e.message}` : describeError(e);
    if (jobId) useStudyStore.getState().upsertJob({ id: jobId, status: 'failed', error: msg });
    return { ok: false, error: msg };
  }
}

export async function cancelSimulationJob(jobId: string): Promise<void> {
  try {
    const j = await api.cancelJob(jobId);
    useStudyStore.getState().upsertJob({ id: jobId, status: j.status, stage: j.stage, progress: j.progress, error: j.error });
  } catch (e) {
    useStudyStore.getState().upsertJob({ id: jobId, error: describeError(e) });
  }
}
