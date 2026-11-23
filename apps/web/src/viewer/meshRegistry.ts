import type { BufferGeometry, Mesh } from 'three';
import { Box3, Matrix4 } from 'three';
import { api, isAbortError, type ApiClient } from '../api/client';
import type { Layer, SimulationSummary } from '../api/types';
import { registerMeshDisposer } from '../store/actions';
import { computeRange } from './scalars';

/** Parse a GLB (single mesh primitive, canonical LPS mm) into a BufferGeometry. Vertices are NOT rescaled. */
export async function parseGlb(buffer: ArrayBuffer): Promise<BufferGeometry> {
  const { GLTFLoader } = await import('three/examples/jsm/loaders/GLTFLoader.js');
  return new Promise((resolve, reject) => {
    new GLTFLoader().parse(
      buffer,
      '',
      (gltf) => {
        gltf.scene.updateMatrixWorld(true);
        let found: Mesh | null = null;
        gltf.scene.traverse((o) => {
          if (!found && (o as Mesh).isMesh) found = o as Mesh;
        });
        const mesh = found as Mesh | null;
        if (!mesh) {
          reject(new Error('GLB contains no mesh'));
          return;
        }
        const g = mesh.geometry.clone();
        // glTF node transforms (if any) are baked in; the contract says positions are already LPS mm.
        const m: Matrix4 = mesh.matrixWorld;
        if (!m.equals(new Matrix4())) g.applyMatrix4(m);
        if (!g.getAttribute('normal')) g.computeVertexNormals();
        g.computeBoundingBox();
        g.computeBoundingSphere();
        resolve(g);
      },
      (err) => reject(err instanceof Error ? err : new Error(String((err as { message?: string })?.message ?? err))),
    );
  });
}

/**
 * Owns the BufferGeometries (non-serialisable, shared by one or two viewports). Viewports/engines
 * only reference them; `dispose()` frees GPU buffers when the study is closed.
 */
export class MeshRegistry {
  private original = new Map<string, BufferGeometry>();
  private deformed = new Map<string, BufferGeometry>();

  getOriginal(id: string) {
    return this.original.get(id);
  }
  getDeformed(id: string) {
    return this.deformed.get(id);
  }
  setOriginal(id: string, g: BufferGeometry) {
    this.original.get(id)?.dispose();
    this.original.set(id, g);
  }
  deformedIds(): string[] {
    return [...this.deformed.keys()];
  }
  clearDeformed() {
    for (const g of this.deformed.values()) g.dispose();
    this.deformed.clear();
  }
  setDeformed(id: string, g: BufferGeometry) {
    this.deformed.get(id)?.dispose();
    this.deformed.set(id, g);
  }
  deformedGeometries(): BufferGeometry[] {
    return [...this.deformed.values()];
  }
  ranges() {
    return {
      displacement: computeRange(this.deformed.values(), 'displacement'),
      uncertainty: computeRange(this.deformed.values(), 'uncertainty'),
    };
  }
  dispose() {
    for (const g of this.original.values()) g.dispose();
    for (const g of this.deformed.values()) g.dispose();
    this.original.clear();
    this.deformed.clear();
  }
  /** World bbox in LPS mm of the loaded originals, for diagnostics. */
  boundsLps(): Box3 {
    const b = new Box3();
    for (const g of this.original.values()) {
      if (!g.boundingBox) g.computeBoundingBox();
      if (g.boundingBox) b.union(g.boundingBox);
    }
    return b;
  }
}

export const meshRegistry = new MeshRegistry();
registerMeshDisposer(() => meshRegistry.dispose());

async function pool<T>(items: T[], limit: number, fn: (t: T) => Promise<void>): Promise<void> {
  let i = 0;
  const workers = Array.from({ length: Math.min(limit, items.length) }, async () => {
    while (i < items.length) {
      const item = items[i++];
      await fn(item);
    }
  });
  await Promise.all(workers);
}

export interface LoaderHooks {
  setStatus(key: string, st: { state: 'loading' | 'ready' | 'error'; error?: string }): void;
  bump(): void;
}

export async function loadOriginalMeshes(
  studyId: string,
  layers: Layer[],
  hooks: LoaderHooks,
  signal: AbortSignal,
  client: ApiClient = api,
): Promise<void> {
  const todo = layers.filter((l) => l.artifact !== null && l.data_status !== 'MISSING' && !meshRegistry.getOriginal(l.id));
  for (const l of todo) hooks.setStatus(`o:${l.id}`, { state: 'loading' });
  await pool(todo, 3, async (l) => {
    try {
      const buf = await client.getLayerMesh(studyId, l.id, { signal });
      const g = await parseGlb(buf);
      if (signal.aborted) {
        g.dispose();
        return;
      }
      meshRegistry.setOriginal(l.id, g);
      hooks.setStatus(`o:${l.id}`, { state: 'ready' });
      hooks.bump();
    } catch (e) {
      if (isAbortError(e) || signal.aborted) return;
      hooks.setStatus(`o:${l.id}`, { state: 'error', error: e instanceof Error ? e.message : String(e) });
    }
  });
}

export async function loadDeformedMeshes(
  studyId: string,
  sim: SimulationSummary,
  hooks: LoaderHooks,
  signal: AbortSignal,
  client: ApiClient = api,
): Promise<string[]> {
  meshRegistry.clearDeformed();
  const ok: string[] = [];
  for (const id of sim.deformed_layer_ids) hooks.setStatus(`d:${id}`, { state: 'loading' });
  await pool(sim.deformed_layer_ids, 3, async (id) => {
    try {
      const buf = await client.getSimulationLayerMesh(studyId, sim.simulation_id, id, { signal });
      const g = await parseGlb(buf);
      if (signal.aborted) {
        g.dispose();
        return;
      }
      meshRegistry.setDeformed(id, g);
      ok.push(id);
      hooks.setStatus(`d:${id}`, { state: 'ready' });
    } catch (e) {
      if (isAbortError(e) || signal.aborted) return;
      hooks.setStatus(`d:${id}`, { state: 'error', error: e instanceof Error ? e.message : String(e) });
    }
  });
  return ok;
}

