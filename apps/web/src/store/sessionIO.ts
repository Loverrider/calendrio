import { buildSession, parseSession, SessionParseError, type SessionFile } from '../core/session';
import { download } from '../core/format';
import { cameraBus } from '../viewer/cameraBus';
import { loadSimulationResult } from './simulationRunner';
import { getSimulationAbort, setSimulationAbort, describeError } from './actions';
import { useStudyStore } from './studyStore';

export function exportSession(): SessionFile | null {
  const snap = useStudyStore.getState().snapshotSession(cameraBus.latest);
  if (!snap) return null;
  const file = buildSession(snap);
  const blob = new Blob([JSON.stringify(file, null, 2)], { type: 'application/json' });
  download(`fdt-session-${file.study_id.slice(0, 8)}.json`, blob);
  return file;
}

export interface ImportResult {
  ok: boolean;
  message: string;
}

/** Validate + apply a session file to the currently open study. Reloads the simulation if one was recorded. */
export async function importSessionText(text: string): Promise<ImportResult> {
  let sf: SessionFile;
  try {
    sf = parseSession(text);
  } catch (e) {
    return { ok: false, message: e instanceof SessionParseError ? e.message : describeError(e) };
  }
  const st = useStudyStore.getState();
  if (!st.manifest) return { ok: false, message: 'Open a study first.' };
  if (st.manifest.study_id !== sf.study_id)
    return { ok: false, message: `Session belongs to study ${sf.study_id.slice(0, 8)}, but ${st.manifest.study_id.slice(0, 8)} is open.` };

  let note = '';
  if (sf.simulation) {
    const ctrl = getSimulationAbort() ?? new AbortController();
    setSimulationAbort(ctrl);
    try {
      await loadSimulationResult(st.manifest.study_id, sf.simulation.simulation_id, ctrl.signal);
    } catch (e) {
      note = ` Simulation ${sf.simulation.simulation_id.slice(0, 8)} could not be restored: ${describeError(e)}.`;
      sf = { ...sf, simulation: null, view_mode: ['displacement', 'uncertainty', 'before_after'].includes(sf.view_mode) ? 'anatomical' : sf.view_mode };
    }
  }
  useStudyStore.getState().applySession(sf);
  return { ok: true, message: `Session restored.${note}` };
}
