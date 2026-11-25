// Bridges the analysed photos (vision.ts) and the pure geometry pipeline: builds its input, runs it in a worker
// (inline when workers are unavailable) and returns the v2 geometry in the v1 scene frame.
import { referenceLandmarks } from '../head';
import type { analyze, Scan } from '../vision';
import { intrinsicsFromExif, type Vec2, type Vec3 } from './camera';
import { runGeometry, type PipelineInput, type PipelineResult, type PipelineView } from './pipeline';

export type GeometryV2 = PipelineResult;
type Inputs = Awaited<ReturnType<typeof analyze>>;

function view(role: PipelineView['role'], yawDeg: number, scan: Scan): PipelineView {
  const { width, height } = scan.canvas;
  return {
    role, yawDeg, width, height, intrinsics: intrinsicsFromExif(scan.exif, width, height),
    labels: scan.mask, labelWidth: scan.width, labelHeight: scan.height,
  };
}

export function pipelineInput({ front, right, left, topology }: Inputs): PipelineInput {
  const { width, height } = front.canvas;
  const frontView = view('front', 0, front);
  frontView.landmarks = front.landmarks!.map((p): Vec2 => [p.x * width, p.y * height]);
  const profile = (role: 'right' | 'left', yawDeg: number, input: Inputs['right']): PipelineView => ({
    ...view(role, yawDeg, input.scan),
    noseAnchor: [input.noseX * input.scan.canvas.width, input.noseY * input.scan.canvas.height],
  });
  return {
    views: [frontView, profile('right', 90, right), profile('left', -90, left)],
    canonical: topology.vertices.map(v => [v[0], v[1], v[2]] as Vec3),
    reference: referenceLandmarks(front, topology.vertices),
  };
}

function inWorker(input: PipelineInput): Promise<PipelineResult> {
  return new Promise<PipelineResult>((resolve, reject) => {
    const worker = new Worker(new URL('./pipeline.worker.ts', import.meta.url), { type: 'module' });
    worker.onmessage = ({ data }: MessageEvent<{ result?: PipelineResult; error?: string }>) => {
      worker.terminate();
      if (data.result) resolve(data.result); else reject(new Error(data.error ?? 'Ricostruzione geometrica non riuscita.'));
    };
    worker.onerror = event => {
      event.preventDefault();
      worker.terminate();
      reject(new Error('Calcolo parallelo non disponibile.'));
    };
    try {
      worker.postMessage(input);
    } catch (error) {
      worker.terminate();
      reject(error);
    }
  });
}

export async function fitGeometry(inputs: Inputs, progress: (message: string) => void): Promise<GeometryV2> {
  progress('Stima della geometria (fotocamere prospettiche)');
  const input = pipelineInput(inputs);
  try {
    return await inWorker(input);
  } catch {
    return runGeometry(input);
  }
}
