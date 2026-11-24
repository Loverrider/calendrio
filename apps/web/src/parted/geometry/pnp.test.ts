import { describe, expect, it } from 'vitest';
import {
  intrinsicsFromFocal35, norm3, poseFromYawPitch, project, rotationAngleDeg, sub3, withFocalPx,
  type Pose, type Vec2, type Vec3,
} from './camera';
import { solvePnP, weakPerspectivePose } from './pnp';
import { canonicalFace, rng } from './testSupport';

const { vertices } = canonicalFace();
const centroid: Vec3 = [0, 0, 0];
for (const v of vertices) for (let k = 0; k < 3; k++) centroid[k] += v[k] / vertices.length;

function observe(truth: Pose, f35: number, sigma: number, seed: number) {
  const intr = intrinsicsFromFocal35(f35, 1200, 1600);
  const { gauss } = rng(seed);
  const points2: Vec2[] = vertices.map(v => {
    const [u, w] = project(intr, truth, v);
    return [u + gauss() * sigma, w + gauss() * sigma];
  });
  return { intr, points2 };
}

const translationError = (a: Pose, b: Pose) => norm3(sub3(a.t, b.t)) / norm3(b.t);

describe('solvePnP', () => {
  // Selfie-like geometry: strong perspective (28 mm eq at 45 cm), head turned and tilted.
  for (const [yaw, pitch, distance] of [[0, 0, 45], [25, 8, 45], [-35, -10, 50], [20, 5, 70]]) {
    it(`recovers pose with fixed focal, yaw ${yaw} pitch ${pitch} distance ${distance}`, () => {
      const truth = poseFromYawPitch(yaw, pitch, distance, centroid, 3);
      const { intr, points2 } = observe(truth, 28, 0.5, 1);
      const result = solvePnP(vertices, points2, { intrinsics: intr })!;
      const rotation = rotationAngleDeg(result.pose.R, truth.R);
      const translation = translationError(result.pose, truth);
      console.log(`pnp fixed focal yaw ${yaw} pitch ${pitch} d ${distance}: rot ${rotation.toFixed(3)} deg, t ${(translation * 100).toFixed(3)} %, rms ${result.rmsPx.toFixed(3)} px`);
      expect(result.converged).toBe(true);
      expect(rotation).toBeLessThan(0.5);
      expect(translation).toBeLessThan(0.01);
      expect(result.rmsPx).toBeLessThan(0.75); // 2D noise of 0.5 px per axis = 0.707 px RMS
    });
  }

  it('estimates the focal length when it is free (28 mm eq at 45 cm, prior 20% off)', () => {
    const truth = poseFromYawPitch(25, 8, 45, centroid);
    const { intr, points2 } = observe(truth, 28, 0.5, 2);
    // Wrong initial focal: 20% high, status prior with sigma 0.4.
    const prior = withFocalPx(intr, intr.fx * 1.2, 'prior', 0.4);
    const result = solvePnP(vertices, points2, { intrinsics: prior, refineFocal: true })!;
    const focalError = Math.abs(result.intrinsics.fx / intr.fx - 1);
    const rotation = rotationAngleDeg(result.pose.R, truth.R);
    const translation = translationError(result.pose, truth);
    console.log(`pnp free focal: focal ${(focalError * 100).toFixed(3)} %, rot ${rotation.toFixed(3)} deg, t ${(translation * 100).toFixed(3)} %`);
    expect(result.intrinsics.status).toBe('fitted');
    expect(focalError).toBeLessThan(0.03);
    expect(rotation).toBeLessThan(0.5);
    expect(translation).toBeLessThan(0.01);
  });

  it('stays within the prior bounds and keeps a good pose when the focal is barely observable (50 mm eq at 1.6 m)', () => {
    const truth = poseFromYawPitch(10, 3, 160, centroid);
    const { intr, points2 } = observe(truth, 50, 0.5, 3);
    const result = solvePnP(vertices, points2, { intrinsics: { ...intr, status: 'prior', sigmaRel: 0.4 }, refineFocal: true })!;
    const focalError = Math.abs(result.intrinsics.fx / intr.fx - 1);
    const rotation = rotationAngleDeg(result.pose.R, truth.R);
    console.log(`pnp weak perspective regime: focal ${(focalError * 100).toFixed(2)} %, rot ${rotation.toFixed(3)} deg, t ${(translationError(result.pose, truth) * 100).toFixed(3)} %`);
    expect(result.intrinsics.fx).toBeGreaterThan(intr.fx * Math.exp(-0.8) * 0.999);
    expect(result.intrinsics.fx).toBeLessThan(intr.fx * Math.exp(0.8) * 1.001);
    expect(rotation).toBeLessThan(1.5);
  });

  it('is robust to gross outliers thanks to the Huber loss', () => {
    const truth = poseFromYawPitch(15, 4, 50, centroid);
    const { intr, points2 } = observe(truth, 30, 0.5, 4);
    const { uniform } = rng(9);
    for (let i = 0; i < points2.length; i += 12) points2[i] = [points2[i][0] + (uniform() - .5) * 200, points2[i][1] + (uniform() - .5) * 200];
    const result = solvePnP(vertices, points2, { intrinsics: intr })!;
    expect(rotationAngleDeg(result.pose.R, truth.R)).toBeLessThan(1);
    expect(translationError(result.pose, truth)).toBeLessThan(0.02);
  });

  it('honours weights, an explicit initial pose and degenerate input', () => {
    const truth = poseFromYawPitch(80, 0, 45, centroid);
    const { intr, points2 } = observe(truth, 28, 0.5, 5);
    // Profile view: only the visible half is used, starting from the nominal pose.
    const weights = vertices.map(v => v[0] < 0 ? 1 : 0);
    const result = solvePnP(vertices, points2, { intrinsics: intr, weights, initial: poseFromYawPitch(90, 0, 45, centroid) })!;
    expect(result.count).toBe(weights.filter(Boolean).length);
    expect(rotationAngleDeg(result.pose.R, truth.R)).toBeLessThan(1);
    expect(solvePnP(vertices.slice(0, 3), points2.slice(0, 3), { intrinsics: intr })).toBeUndefined();
    expect(weakPerspectivePose(vertices, points2, intr, vertices.map(() => 0))).toBeUndefined();
  });
});
