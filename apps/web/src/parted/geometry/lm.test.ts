import { describe, expect, it } from 'vitest';
import { cameraToScene, mulVec3, rotationAngleDeg, rotationFromVector, rotationToVector, type Vec3 } from './camera';
import { levenbergMarquardt, solveCholesky } from './lm';
import { rng } from './testSupport';

describe('solveCholesky', () => {
  it('solves a symmetric positive definite system and rejects an indefinite one', () => {
    const a = Float64Array.from([4, 1, 1, 3]);
    const x = solveCholesky(a, Float64Array.from([1, 2]), 2)!;
    expect(4 * x[0] + x[1]).toBeCloseTo(1, 12);
    expect(x[0] + 3 * x[1]).toBeCloseTo(2, 12);
    expect(solveCholesky(Float64Array.from([1, 2, 2, 1]), Float64Array.from([1, 1]), 2)).toBeUndefined();
  });
});

describe('levenbergMarquardt', () => {
  it('minimises the Rosenbrock function with forward differences and with an analytic Jacobian', () => {
    const f = (x: Float64Array) => [10 * (x[1] - x[0] * x[0]), 1 - x[0]];
    const numeric = levenbergMarquardt(f, [-1.2, 1], { maxIterations: 200 });
    expect(numeric.converged).toBe(true);
    expect(numeric.x[0]).toBeCloseTo(1, 5);
    expect(numeric.x[1]).toBeCloseTo(1, 5);
    expect(numeric.cost).toBeLessThan(1e-12);
    const analytic = levenbergMarquardt(f, [-1.2, 1], {
      maxIterations: 200,
      jacobian: x => Float64Array.from([-20 * x[0], 10, -1, 0]),
    });
    expect(analytic.x[0]).toBeCloseTo(1, 6);
    expect(analytic.x[1]).toBeCloseTo(1, 6);
  });

  it('fits a noisy line close to the least-squares solution', () => {
    const { uniform, gauss } = rng(7);
    const xs = Array.from({ length: 200 }, () => uniform() * 10);
    const ys = xs.map(x => 2.5 * x - 1 + gauss() * 0.3);
    const result = levenbergMarquardt(p => xs.map((x, i) => p[0] * x + p[1] - ys[i]), [0, 0]);
    // closed-form least squares
    const n = xs.length, sx = xs.reduce((a, b) => a + b), sy = ys.reduce((a, b) => a + b);
    const sxx = xs.reduce((a, b) => a + b * b, 0), sxy = xs.reduce((a, x, i) => a + x * ys[i], 0);
    const slope = (n * sxy - sx * sy) / (n * sxx - sx * sx), intercept = (sy - slope * sx) / n;
    expect(result.x[0]).toBeCloseTo(slope, 7);
    expect(result.x[1]).toBeCloseTo(intercept, 6);
    expect(Math.abs(result.x[0] - 2.5)).toBeLessThan(0.05);
    expect(result.rms).toBeGreaterThan(0.2);
    expect(result.rms).toBeLessThan(0.4);
  });

  it('recovers a known rigid transform from 3D correspondences', () => {
    const { gauss } = rng(11);
    const points: Vec3[] = Array.from({ length: 40 }, () => [gauss(), gauss(), gauss()]);
    const truthR = rotationFromVector([0.4, -0.7, 0.3]);
    const truthT: Vec3 = [0.5, -1, 2];
    const targets = points.map(p => mulVec3(truthR, p).map((v, i) => v + truthT[i]) as Vec3);
    const result = levenbergMarquardt(x => {
      const R = rotationFromVector([x[0], x[1], x[2]]);
      return points.flatMap((p, i) => {
        const q = mulVec3(R, p);
        return [q[0] + x[3] - targets[i][0], q[1] + x[4] - targets[i][1], q[2] + x[5] - targets[i][2]];
      });
    }, [0, 0, 0, 0, 0, 0]);
    expect(result.converged).toBe(true);
    expect(rotationAngleDeg(rotationFromVector(result.x.slice(0, 3)), truthR)).toBeLessThan(1e-6);
    expect(result.x[3]).toBeCloseTo(0.5, 8);
    expect(result.x[4]).toBeCloseTo(-1, 8);
    expect(result.x[5]).toBeCloseTo(2, 8);
    // sanity of the helper used by the model
    expect(cameraToScene({ R: truthR, t: truthT }, [0, 0, 0]).length).toBe(3);
    expect(rotationToVector(truthR)[0]).toBeCloseTo(0.4, 8);
  });

  it('ignores outliers with the Huber loss', () => {
    const { uniform } = rng(3);
    const xs = Array.from({ length: 100 }, () => uniform() * 10);
    const ys = xs.map((x, i) => 2 * x + 1 + (i % 10 === 0 ? 40 : 0));
    const residuals = (p: Float64Array) => xs.map((x, i) => p[0] * x + p[1] - ys[i]);
    const plain = levenbergMarquardt(residuals, [0, 0]);
    const robust = levenbergMarquardt(residuals, [0, 0], { huber: 1, maxIterations: 200 });
    expect(Math.abs(plain.x[1] - 1)).toBeGreaterThan(2);
    // Huber bounds the influence of the outliers (it does not remove it): far better than least squares.
    expect(Math.abs(robust.x[0] - 2)).toBeLessThan(0.02);
    expect(Math.abs(robust.x[1] - 1)).toBeLessThan(0.3);
    expect(Math.abs(robust.x[1] - 1)).toBeLessThan(Math.abs(plain.x[1] - 1) / 5);
    // same result with an analytic Jacobian
    const analytic = levenbergMarquardt(residuals, [0, 0], {
      huber: 1, maxIterations: 200,
      jacobian: () => Float64Array.from(xs.flatMap(x => [x, 1])),
    });
    expect(analytic.x[0]).toBeCloseTo(robust.x[0], 4);
  });

  it('keeps parameters inside soft priors and hard bounds', () => {
    // minimise (x - 10)^2 ; a prior pulls towards 0 and bounds cap at 6.
    const f = (x: Float64Array) => [x[0] - 10];
    const prior = levenbergMarquardt(f, [0], { priors: [{ index: 0, mean: 0, sigma: 1 }] });
    expect(prior.x[0]).toBeCloseTo(5, 6); // weights 1 and 1: midpoint
    const capped = levenbergMarquardt(f, [0], { upper: [6] });
    expect(capped.x[0]).toBeCloseTo(6, 9);
    const floor = levenbergMarquardt(f, [20], { lower: [12] });
    expect(floor.x[0]).toBeCloseTo(12, 9);
  });

  it('caps the step per iteration with maxStep', () => {
    const f = (x: Float64Array) => [x[0] - 10];
    const capped = levenbergMarquardt(f, [0], { maxStep: [1], maxIterations: 3 });
    expect(capped.x[0]).toBeLessThanOrEqual(3 + 1e-9);
    expect(capped.converged).toBe(false);
    const free = levenbergMarquardt(f, [0], { maxStep: [1], maxIterations: 50 });
    expect(free.x[0]).toBeCloseTo(10, 6);
  });

  it('reports the failure to converge when the iteration budget is too small', () => {
    const f = (x: Float64Array) => [10 * (x[1] - x[0] * x[0]), 1 - x[0]];
    const result = levenbergMarquardt(f, [-1.2, 1], { maxIterations: 2 });
    expect(result.converged).toBe(false);
    expect(result.reason).toBe('max-iterations');
    expect(result.cost).toBeLessThan(result.initialCost);
  });
});
