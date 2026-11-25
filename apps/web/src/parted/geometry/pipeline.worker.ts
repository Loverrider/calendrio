import { runGeometry, type PipelineInput } from './pipeline';

self.onmessage = ({ data }: MessageEvent<PipelineInput>) => {
  try {
    self.postMessage({ result: runGeometry(data) });
  } catch (error) {
    self.postMessage({ error: error instanceof Error ? error.message : String(error) });
  }
};
