// Metric scale from the iris. The human iris (horizontal visible diameter) is 11.7 mm with a population
// standard deviation of about 0.5 mm. MediaPipe's 478-point model gives, for each iris, the centre and four
// ring points: right eye 468 (centre), 469..472; left eye 473 (centre), 474..477. The ring order is right,
// top, left, bottom (checked on the demo photo), so the opposite pairs are (469, 471) and (470, 472).
//
// Method: unproject the ring points onto the iris plane (through the eye-corner midpoint of the fitted
// 3D landmarks, normal = head forward +Z) with the calibrated camera, which corrects for distance, focal
// length, perspective and the foreshortening caused by head yaw; the diameter is the distance of the
// two points of each pair. meters_per_unit = 11.7 mm / diameter in scene units.
//
// Known biases (not corrected): the gaze direction is assumed to be the head forward direction (cos of a
// 5 degree deviation = 0.4%); the iris sits a few millimetres in front of the corner plane (about 1-2% at
// 50 cm, less when farther away); lens distortion is ignored.
import { add3, dot3, norm3, pixelRay, scale3, sub3, type Intrinsics, type Pose, type Vec2, type Vec3 } from './camera';

export const IRIS_DIAMETER_MM = 11.7;
export const IRIS_SIGMA_MM = 0.5;

const eyes = [
  { name: 'right', ring: [469, 470, 471, 472], corners: [33, 133] },
  { name: 'left', ring: [474, 475, 476, 477], corners: [362, 263] },
] as const;

export type IrisScaleInput = {
  // Landmarks in pixels (at least 478: the iris points are 468..477).
  landmarks: ArrayLike<Vec2>;
  // Fitted 3D landmarks in scene units (at least 468), used for the depth of the eye plane.
  landmarks3D: ArrayLike<Vec3>;
  intrinsics: Intrinsics;
  pose: Pose;
  // 1-sigma landmark noise in pixels (default 0.7).
  noisePx?: number;
};

export type IrisScale = {
  status: 'estimated';
  irisDiameterUnits: number;
  metersPerUnit: number;
  // 1-sigma relative uncertainty of metersPerUnit (population spread of the iris + landmark noise).
  sigmaRel: number;
  // 95% interval of metersPerUnit.
  interval: [number, number];
  // Number of diameters averaged (up to 4).
  measurements: number;
  // Diameter per eye in scene units.
  perEye: { right?: number; left?: number };
};

export function estimateIrisScale(input: IrisScaleInput): IrisScale | undefined {
  const { landmarks, landmarks3D, intrinsics, pose, noisePx = 0.7 } = input;
  if (landmarks.length < 478 || landmarks3D.length < 468) return undefined;
  const normal: Vec3 = [0, 0, 1];
  const diameters: number[] = [];
  const pixelLengths: number[] = [];
  const perEye: IrisScale['perEye'] = {};
  for (const eye of eyes) {
    const a = landmarks3D[eye.corners[0]], b = landmarks3D[eye.corners[1]];
    const plane = scale3(add3(a, b), .5);
    const points = eye.ring.map(index => {
      const [u, v] = landmarks[index];
      if (!Number.isFinite(u) || !Number.isFinite(v)) return undefined;
      const ray = pixelRay(intrinsics, pose, u, v);
      const denominator = dot3(normal, ray.direction);
      if (Math.abs(denominator) < 1e-3) return undefined;
      const s = dot3(normal, sub3(plane, ray.origin)) / denominator;
      return s > 0 ? add3(ray.origin, scale3(ray.direction, s)) : undefined;
    });
    const eyeDiameters: number[] = [];
    for (const [i, j] of [[0, 2], [1, 3]]) {
      const p = points[i], q = points[j];
      if (!p || !q) continue;
      const d = norm3(sub3(p, q));
      if (d > 0 && Number.isFinite(d)) {
        eyeDiameters.push(d);
        pixelLengths.push(Math.hypot(landmarks[eye.ring[i]][0] - landmarks[eye.ring[j]][0], landmarks[eye.ring[i]][1] - landmarks[eye.ring[j]][1]));
      }
    }
    if (eyeDiameters.length) perEye[eye.name] = eyeDiameters.reduce((s, v) => s + v, 0) / eyeDiameters.length;
    diameters.push(...eyeDiameters);
  }
  if (!diameters.length) return undefined;
  const irisDiameterUnits = diameters.reduce((s, v) => s + v, 0) / diameters.length;
  const metersPerUnit = IRIS_DIAMETER_MM / 1000 / irisDiameterUnits;
  // Landmark noise: each diameter has two noisy end points; the diameters are averaged.
  const meanPixels = pixelLengths.reduce((s, v) => s + v, 0) / pixelLengths.length;
  const noiseRel = Math.SQRT2 * noisePx / Math.max(meanPixels, 1e-6) / Math.sqrt(diameters.length);
  const populationRel = IRIS_SIGMA_MM / IRIS_DIAMETER_MM;
  const sigmaRel = Math.hypot(populationRel, noiseRel);
  return {
    status: 'estimated',
    irisDiameterUnits,
    metersPerUnit,
    sigmaRel,
    interval: [metersPerUnit * (1 - 1.96 * sigmaRel), metersPerUnit * (1 + 1.96 * sigmaRel)],
    measurements: diameters.length,
    perEye,
  };
}
