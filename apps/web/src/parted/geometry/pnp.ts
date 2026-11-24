// Perspective-n-Point: camera pose (and optionally the focal length) from 2D-3D correspondences.
// Initialised by a weak-perspective (scaled orthographic) solution, refined with Levenberg-Marquardt and a
// Huber loss on the reprojection error in pixels. Scene frame = frame of the 3D points; the result maps
// scene to camera (OpenCV: x right, y down, z forward).
import {
  cross3, mul3, normalize3, norm3, project, rotationFromVector, sub3, withFocalPx,
  type Intrinsics, type Mat3, type Pose, type Vec2, type Vec3,
} from './camera';
import { levenbergMarquardt } from './lm';

export type PnPOptions = {
  intrinsics: Intrinsics;
  // Estimate the focal length too, bounded to +-2 sigma of intrinsics.sigmaRel (log scale) and pulled to the prior.
  refineFocal?: boolean;
  // Huber threshold in pixels.
  huberPx?: number;
  // Per-point weights (0 = ignore). Default 1.
  weights?: ArrayLike<number>;
  // Start from this pose instead of the weak-perspective solution.
  initial?: Pose;
  maxIterations?: number;
};

export type PnPResult = {
  pose: Pose;
  intrinsics: Intrinsics;
  // RMS reprojection error (px) over the points with weight > 0.
  rmsPx: number;
  // Points with reprojection error below the Huber threshold.
  inliers: number;
  count: number;
  converged: boolean;
  iterations: number;
};

const det3 = (m: number[]) => m[0] * (m[4] * m[8] - m[5] * m[7]) - m[1] * (m[3] * m[8] - m[5] * m[6]) + m[2] * (m[3] * m[7] - m[4] * m[6]);

// 3x3 solve by Cramer's rule; undefined if singular.
function solve3(a: number[], b: Vec3): Vec3 | undefined {
  const det = det3(a);
  if (Math.abs(det) < 1e-18) return undefined;
  const column = (c: number) => {
    const m = [...a];
    m[c] = b[0]; m[3 + c] = b[1]; m[6 + c] = b[2];
    return det3(m) / det;
  };
  return [column(0), column(1), column(2)];
}

// Weak-perspective initial pose: fit u = A X + b (A is 2x3), then A = s [r1; r2].
export function weakPerspectivePose(points3: ArrayLike<Vec3>, points2: ArrayLike<Vec2>, intr: Intrinsics, weights?: ArrayLike<number>): Pose | undefined {
  let sw = 0;
  const mean3: Vec3 = [0, 0, 0], mean2: Vec2 = [0, 0];
  const w = (i: number) => weights ? weights[i] : 1;
  for (let i = 0; i < points3.length; i++) {
    const wi = w(i);
    if (!(wi > 0)) continue;
    sw += wi;
    for (let k = 0; k < 3; k++) mean3[k] += wi * points3[i][k];
    mean2[0] += wi * points2[i][0]; mean2[1] += wi * points2[i][1];
  }
  if (sw <= 0) return undefined;
  for (let k = 0; k < 3; k++) mean3[k] /= sw;
  mean2[0] /= sw; mean2[1] /= sw;
  const normal = new Array<number>(9).fill(0);
  const rhsU: Vec3 = [0, 0, 0], rhsV: Vec3 = [0, 0, 0];
  for (let i = 0; i < points3.length; i++) {
    const wi = w(i);
    if (!(wi > 0)) continue;
    const d = sub3(points3[i], mean3);
    const du = points2[i][0] - mean2[0], dv = points2[i][1] - mean2[1];
    for (let a = 0; a < 3; a++) {
      for (let b = 0; b < 3; b++) normal[a * 3 + b] += wi * d[a] * d[b];
      rhsU[a] += wi * d[a] * du;
      rhsV[a] += wi * d[a] * dv;
    }
  }
  const a1 = solve3(normal, rhsU), a2 = solve3(normal, rhsV);
  if (!a1 || !a2) return undefined;
  const s1 = norm3(a1), s2 = norm3(a2);
  if (s1 < 1e-12 || s2 < 1e-12) return undefined;
  const r1 = normalize3(a1), r2 = normalize3(a2);
  const r3 = normalize3(cross3(r1, r2));
  // Symmetric orthonormalisation of the first two rows around their bisector.
  const bisector = normalize3([r1[0] + r2[0], r1[1] + r2[1], r1[2] + r2[2]]);
  const across = normalize3(sub3(r1, r2));
  const s = Math.SQRT1_2;
  const o1: Vec3 = [s * (bisector[0] + across[0]), s * (bisector[1] + across[1]), s * (bisector[2] + across[2])];
  const o2: Vec3 = [s * (bisector[0] - across[0]), s * (bisector[1] - across[1]), s * (bisector[2] - across[2])];
  const R: Mat3 = [...o1, ...o2, ...r3];
  // Re-orthogonalise the third row against the first two to remove the residual skew.
  const row3 = normalize3(cross3(o1, o2));
  R[6] = row3[0]; R[7] = row3[1]; R[8] = row3[2];
  const depth = intr.fx / ((s1 + s2) / 2);
  const centre: Vec3 = [(mean2[0] - intr.cx) / intr.fx * depth, (mean2[1] - intr.cy) / intr.fy * depth, depth];
  const rotated: Vec3 = [
    R[0] * mean3[0] + R[1] * mean3[1] + R[2] * mean3[2],
    R[3] * mean3[0] + R[4] * mean3[1] + R[5] * mean3[2],
    R[6] * mean3[0] + R[7] * mean3[1] + R[8] * mean3[2],
  ];
  return { R, t: sub3(centre, rotated) };
}

export function solvePnP(points3: ArrayLike<Vec3>, points2: ArrayLike<Vec2>, options: PnPOptions): PnPResult | undefined {
  const { intrinsics, refineFocal = false, huberPx = 3, weights, maxIterations = 60 } = options;
  const count = Math.min(points3.length, points2.length);
  const used: number[] = [];
  for (let i = 0; i < count; i++) {
    const wi = weights ? weights[i] : 1;
    if (wi > 0 && Number.isFinite(points2[i][0]) && Number.isFinite(points2[i][1])) used.push(i);
  }
  if (used.length < 4) return undefined;
  const p3 = used.map(i => points3[i]), p2 = used.map(i => points2[i]);
  const w = weights ? used.map(i => Math.sqrt(weights[i])) : undefined;

  const start = options.initial ?? weakPerspectivePose(p3, p2, intrinsics, w ? w.map(v => v * v) : undefined);
  if (!start) return undefined;

  const logF0 = Math.log(intrinsics.fx);
  const unknowns = refineFocal ? 7 : 6;
  const pose = (x: ArrayLike<number>): Pose => ({ R: mul3(rotationFromVector(x), start.R), t: [start.t[0] + x[3], start.t[1] + x[4], start.t[2] + x[5]] });
  const camera = (x: ArrayLike<number>) => refineFocal ? withFocalPx(intrinsics, Math.exp(x[6]), 'fitted') : intrinsics;
  const residuals = (x: Float64Array) => {
    const p = pose(x), intr = camera(x);
    const out = new Float64Array(used.length * 2);
    for (let i = 0; i < used.length; i++) {
      const [u, v] = project(intr, p, p3[i]);
      // Points behind the camera get a large finite residual instead of NaN.
      const wi = w ? w[i] : 1;
      out[2 * i] = Number.isFinite(u) ? (u - p2[i][0]) * wi : 1e4;
      out[2 * i + 1] = Number.isFinite(v) ? (v - p2[i][1]) * wi : 1e4;
    }
    return out;
  };
  const x0 = new Array<number>(unknowns).fill(0);
  if (refineFocal) x0[6] = logF0;
  const sigma = Math.max(1e-3, intrinsics.sigmaRel);
  const fit = levenbergMarquardt(residuals, x0, {
    maxIterations,
    huber: huberPx,
    ...(refineFocal ? {
      priors: [{ index: 6, mean: logF0, sigma }],
      lower: [-Infinity, -Infinity, -Infinity, -Infinity, -Infinity, -Infinity, logF0 - 2 * sigma],
      upper: [Infinity, Infinity, Infinity, Infinity, Infinity, Infinity, logF0 + 2 * sigma],
    } : {}),
  });
  const finalPose = pose(fit.x), finalIntr = camera(fit.x);
  let sum = 0, inliers = 0;
  for (let i = 0; i < used.length; i++) {
    const [u, v] = project(finalIntr, finalPose, p3[i]);
    const e = Math.hypot(u - p2[i][0], v - p2[i][1]);
    sum += e * e;
    if (e < huberPx) inliers++;
  }
  return {
    pose: finalPose, intrinsics: finalIntr, rmsPx: Math.sqrt(sum / used.length), inliers, count: used.length,
    converged: fit.converged, iterations: fit.iterations,
  };
}
