import { describe, expect, it } from 'vitest';
import { intrinsicsFromFocal35, poseFromYawPitch, project, type Vec2, type Vec3 } from './camera';
import { estimateIrisScale, IRIS_DIAMETER_MM } from './irisScale';
import { canonicalFace, rng } from './testSupport';

const { vertices } = canonicalFace();
// Canonical model is in centimetres: 0.01 m per unit.
const TRUE_MPU = 0.01;
const radius = IRIS_DIAMETER_MM / 1000 / TRUE_MPU / 2;
const intr = intrinsicsFromFocal35(28, 1200, 1600);

// 478 landmarks: the canonical 468 projected, plus iris circles lying in the eye-corner plane.
function observe(yaw: number, pitch: number, distance: number, sigma: number, seed: number, diameterScale = 1) {
  const pose = poseFromYawPitch(yaw, pitch, distance, [0, 0.7, 4], 2);
  const { gauss } = rng(seed);
  const noisy = (p: Vec3): Vec2 => {
    const [u, v] = project(intr, pose, p);
    return [u + gauss() * sigma, v + gauss() * sigma];
  };
  const landmarks: Vec2[] = vertices.map(noisy);
  for (const [c0, c1] of [[33, 133], [362, 263]]) {
    const a = vertices[c0], b = vertices[c1];
    const centre: Vec3 = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2];
    const r = radius * diameterScale;
    landmarks.push(noisy(centre));
    // right, top, left, bottom (MediaPipe order)
    for (const [dx, dy] of [[1, 0], [0, 1], [-1, 0], [0, -1]]) landmarks.push(noisy([centre[0] + dx * r, centre[1] + dy * r, centre[2]]));
  }
  return { landmarks, pose };
}

describe('estimateIrisScale', () => {
  for (const [yaw, pitch, distance] of [[0, 0, 50], [12, 3, 50], [-20, -5, 40], [8, 0, 120]]) {
    it(`recovers meters_per_unit within 3% (yaw ${yaw}, distance ${distance})`, () => {
      const { landmarks, pose } = observe(yaw, pitch, distance, 0.3, 21);
      const result = estimateIrisScale({ landmarks, landmarks3D: vertices, intrinsics: intr, pose, noisePx: 0.3 })!;
      const error = Math.abs(result.metersPerUnit / TRUE_MPU - 1);
      console.log(`iris yaw ${yaw} d ${distance}: mpu error ${(error * 100).toFixed(2)} %, sigmaRel ${(result.sigmaRel * 100).toFixed(2)} %`);
      expect(result.status).toBe('estimated');
      expect(result.measurements).toBe(4);
      expect(error).toBeLessThan(0.03);
      expect(result.interval[0]).toBeLessThan(TRUE_MPU);
      expect(result.interval[1]).toBeGreaterThan(TRUE_MPU);
      expect(result.irisDiameterUnits * result.metersPerUnit).toBeCloseTo(IRIS_DIAMETER_MM / 1000, 12);
      expect(result.perEye.right).toBeGreaterThan(0);
      expect(result.perEye.left).toBeGreaterThan(0);
    });
  }

  it('scales with the actual iris size (a 6% larger iris gives a 6% smaller scale)', () => {
    const { landmarks, pose } = observe(5, 0, 50, 0, 1, 1.06);
    const result = estimateIrisScale({ landmarks, landmarks3D: vertices, intrinsics: intr, pose })!;
    expect(result.metersPerUnit / TRUE_MPU).toBeCloseTo(1 / 1.06, 3);
  });

  it('has an interval that covers the truth in at least 90% of noisy trials', () => {
    let covered = 0, errorSum = 0;
    const trials = 200;
    for (let k = 0; k < trials; k++) {
      const { landmarks, pose } = observe(10, 2, 50, 0.7, 100 + k);
      const result = estimateIrisScale({ landmarks, landmarks3D: vertices, intrinsics: intr, pose, noisePx: 0.7 })!;
      if (result.interval[0] <= TRUE_MPU && TRUE_MPU <= result.interval[1]) covered++;
      errorSum += result.metersPerUnit / TRUE_MPU - 1;
    }
    expect(covered / trials).toBeGreaterThanOrEqual(0.9);
    expect(Math.abs(errorSum / trials)).toBeLessThan(0.01); // unbiased
  });

  it('returns undefined without iris points or with unusable rays', () => {
    const { landmarks, pose } = observe(0, 0, 50, 0, 1);
    expect(estimateIrisScale({ landmarks: landmarks.slice(0, 468), landmarks3D: vertices, intrinsics: intr, pose })).toBeUndefined();
    const broken = landmarks.map((p, i): Vec2 => i >= 468 ? [NaN, NaN] : p);
    expect(estimateIrisScale({ landmarks: broken, landmarks3D: vertices, intrinsics: intr, pose })).toBeUndefined();
  });
});
