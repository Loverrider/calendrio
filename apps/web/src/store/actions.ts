import { api, ApiError, isAbortError } from '../api/client';
import type { StudyManifest } from '../api/types';
import { useStudyStore } from './studyStore';
import { cameraBus } from '../viewer/cameraBus';

let disposeMeshes: (() => void) | null = null;

/** Let the viewer attach cleanup after it loads while study actions stay available on intake. */
export function registerMeshDisposer(dispose: () => void): void {
  disposeMeshes = dispose;
}

/** Fetch the manifest and open the overview. Throws ApiError (404 = ingestion not finished). */
export async function openStudy(studyId: string, signal?: AbortSignal): Promise<StudyManifest> {
  const m = await api.getStudy(studyId, { signal });
  resetViewerState();
  useStudyStore.getState().loadStudy(m);
  return m;
}

export function resetViewerState(): void {
  simulationAbort?.abort();
  simulationAbort = null;
  disposeMeshes?.();
  cameraBus.reset();
}

export function closeStudy(): void {
  resetViewerState();
  useStudyStore.getState().closeStudy();
}

export function describeError(e: unknown): string {
  if (e instanceof ApiError) return e.status === 404 ? `${e.message} (not found or not ready yet)` : e.message;
  if (e instanceof Error) return e.message;
  return String(e);
}

export { isAbortError };

let simulationAbort: AbortController | null = null;
export function setSimulationAbort(c: AbortController | null): void {
  simulationAbort = c;
}
export function getSimulationAbort(): AbortController | null {
  return simulationAbort;
}
