import type { CameraPoseLps } from '../core/session';

type Listener = (pose: CameraPoseLps, sourceId: string) => void;

/**
 * Tiny pub/sub that keeps two viewports on the same camera pose (Before/After) and exposes the
 * latest pose for session export without re-rendering React on every camera move.
 */
class CameraBus {
  latest: CameraPoseLps | null = null;
  private listeners = new Set<Listener>();
  publish(pose: CameraPoseLps, sourceId: string): void {
    this.latest = pose;
    for (const l of this.listeners) l(pose, sourceId);
  }
  subscribe(l: Listener): () => void {
    this.listeners.add(l);
    return () => this.listeners.delete(l);
  }
  reset(): void {
    this.latest = null;
  }
}

export const cameraBus = new CameraBus();
