// Camera conventions shared by the viewer and the benchmark hook (window.__partedBench, active only with ?bench).
// Yaw: 0 = frontal, positive = camera moves towards the subject's RIGHT side (right = +90, left = -90, back = 180).
// Pitch: positive = camera above the target, looking down. Scene axes: +y up, the face looks towards +z.
export const cameraFovDeg = 31;
export const cameraTarget = [0, .603, -.10] as const;
export const minHomeDistance = 3.72;
export const widthFitFactor = 2.55;

export type Vec3 = [number, number, number];
export type BenchEngine = 'fibres' | 'legacy';
export type BenchViewName = 'front' | 'right' | 'left' | 'back';

export type BenchInfo = {
  fovDeg: number;
  target: Vec3;
  distance: number;
  distanceRule: string;
  up: 'y';
  yawDeg: Record<BenchViewName, number>;
  standardViewPitchDeg: number;
  yawConvention: string;
  pitchConvention: string;
};

export type BenchRenderOptions = {
  engine: BenchEngine;
  yawDeg: number;
  pitchDeg: number;
  width: number;
  height: number;
};

export type PartedBench = {
  ready(): boolean;
  info(): BenchInfo;
  renderView(options: BenchRenderOptions): Promise<string>;
};

declare global {
  interface Window { __partedBench?: PartedBench }
}

export const benchEnabled = () => typeof location !== 'undefined' && new URLSearchParams(location.search).has('bench');

// Distance used by the standard views for a viewport of the given width/height aspect.
export const homeDistanceFor = (aspect: number) => Math.max(minHomeDistance, widthFitFactor / Math.max(1e-6, aspect));

// scene.ts stores view positions as the spherical theta of the camera (theta > 0 = camera at +x = the subject's left);
// the benchmark yaw has the opposite sign.
export const yawFromTheta = (theta: number) => 0 - theta * 180 / Math.PI;

export function benchCameraPosition(yawDeg: number, pitchDeg: number, distance: number, target: readonly number[] = cameraTarget): Vec3 {
  const yaw = yawDeg * Math.PI / 180, pitch = pitchDeg * Math.PI / 180;
  return [
    target[0] - distance * Math.cos(pitch) * Math.sin(yaw),
    target[1] + distance * Math.sin(pitch),
    target[2] + distance * Math.cos(pitch) * Math.cos(yaw),
  ];
}
