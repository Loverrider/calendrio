import { describe, expect, it } from 'vitest';
import { intrinsicsFromFocal35, norm3, poseFromYawPitch, project, rotationAngleDeg, rotationFromVector, sub3, mulVec3, scale3, add3, type Vec3 } from './camera';
import { applySimilarity, applySimilarityToPose, umeyama } from './similarity';
import { canonicalFace, rng } from './testSupport';

describe('umeyama', () => {
  it('recovers an exact similarity from 468 points', () => {
    const { vertices } = canonicalFace();
    const R = rotationFromVector([0.3, -0.8, 0.5]);
    const truth = { scale: 0.0566, R, t: [0.1, -0.4, 0.7] as Vec3 };
    const dst = vertices.map(p => add3(scale3(mulVec3(R, p), truth.scale), truth.t));
    const found = umeyama(vertices, dst);
    expect(found.scale).toBeCloseTo(truth.scale, 10);
    expect(rotationAngleDeg(found.R, R)).toBeLessThan(1e-6);
    found.t.forEach((v, i) => expect(v).toBeCloseTo(truth.t[i], 9));
  });

  it('is least-squares optimal under noise (error well below the noise) and handles a near-identity rotation', () => {
    const { vertices } = canonicalFace();
    const { gauss } = rng(4);
    const R = rotationFromVector([0.01, 0.02, -0.01]);
    const dst = vertices.map(p => add3(add3(scale3(mulVec3(R, p), 2), [1, 2, 3]), [gauss() * .2, gauss() * .2, gauss() * .2]));
    const found = umeyama(vertices, dst);
    expect(Math.abs(found.scale - 2)).toBeLessThan(0.01);
    expect(rotationAngleDeg(found.R, R)).toBeLessThan(0.5);
  });

  it('transforms a camera so that it sees the transformed points at the same pixels', () => {
    const { vertices } = canonicalFace();
    const sim = { scale: 0.06, R: rotationFromVector([0.1, 0.4, -0.2]), t: [0.2, 0.5, -0.3] as Vec3 };
    const pose = poseFromYawPitch(30, 5, 55, [0, 0, 4], 2);
    const intr = intrinsicsFromFocal35(35, 1000, 1400);
    const moved = applySimilarityToPose(sim, pose);
    for (const p of vertices.slice(0, 40)) {
      const a = project(intr, pose, p), b = project(intr, moved, applySimilarity(sim, p));
      expect(norm3(sub3([a[0], a[1], 0], [b[0], b[1], 0]))).toBeLessThan(1e-6);
      expect(b[2]).toBeCloseTo(a[2] * sim.scale, 9);
    }
  });
});
