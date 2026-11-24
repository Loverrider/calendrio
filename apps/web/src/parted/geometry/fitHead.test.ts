import { describe, expect, it } from 'vitest';
import {
  cameraCenter, dot3, intrinsicsFromFocal35, norm3, normalize3, poseFromYawPitch, project, rotationAngleDeg, sub3,
  type Intrinsics, type Pose, type Vec2, type Vec3,
} from './camera';
import {
  distanceTransform, fitHead, initialSkull, sampleField, signedDistanceField, skullContour, skullRearZ,
  type FitView, type Skull,
} from './fitHead';
import { levenbergMarquardt } from './lm';
import { canonicalFace, convexHull, faceWidth, fillConvex, meshNormals, rng } from './testSupport';

describe('distance transform', () => {
  it('matches a brute-force Euclidean distance on random feature pixels', () => {
    const width = 37, height = 29;
    const { uniform } = rng(5);
    const feature = new Uint8Array(width * height);
    for (let i = 0; i < 12; i++) feature[Math.floor(uniform() * feature.length)] = 1;
    const result = distanceTransform(feature, width, height);
    const points: Vec2[] = [];
    feature.forEach((value, i) => { if (value) points.push([i % width, Math.floor(i / width)]); });
    for (let i = 0; i < feature.length; i++) {
      const x = i % width, y = Math.floor(i / width);
      const expected = Math.min(...points.map(p => Math.hypot(p[0] - x, p[1] - y)));
      expect(result[i]).toBeCloseTo(expected, 4);
    }
  });

  it('gives a signed field that is zero on the boundary and exact for a disc', () => {
    const size = 200, radius = 60;
    const mask = new Uint8Array(size * size);
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) mask[y * size + x] = Math.hypot(x + .5 - 100, y + .5 - 100) < radius ? 1 : 0;
    const field = signedDistanceField(mask, size, size);
    for (const [u, v] of [[100, 100], [100 + radius, 100], [100 - radius - 10, 100], [100, 100 + 30], [10, 10]]) {
      const expected = radius - Math.hypot(u - 100, v - 100);
      // The EDT is exact to the pixel grid; the discretised disc edge adds up to about one pixel.
      expect(Math.abs(sampleField(field, u, v) - expected)).toBeLessThan(1.5);
    }
    expect(sampleField(field, 100 + radius, 100)).toBeCloseTo(0, 0);
    expect(sampleField(field, 100, 100)).toBeGreaterThan(55);
    expect(sampleField(field, 5, 5)).toBeLessThan(-50);
    // all-foreground and all-background masks stay finite
    expect(Number.isFinite(signedDistanceField(new Uint8Array(16).fill(1), 4, 4).data[0])).toBe(true);
    expect(Number.isFinite(signedDistanceField(new Uint8Array(16), 4, 4).data[0])).toBe(true);
  });
});

describe('skull helpers', () => {
  const skull: Skull = { cy: 2, cz: -3, a: 7, b: 9, c: 10 };
  it('samples contour points on the ellipsoid whose normals are perpendicular to the view ray', () => {
    const camera: Vec3 = [30, 5, 60];
    const points = skullContour(skull, camera, 64)!;
    for (const p of points) {
      const level = (p[0] / skull.a) ** 2 + ((p[1] - skull.cy) / skull.b) ** 2 + ((p[2] - skull.cz) / skull.c) ** 2;
      expect(level).toBeCloseTo(1, 9);
      const normal: Vec3 = [p[0] / skull.a ** 2, (p[1] - skull.cy) / skull.b ** 2, (p[2] - skull.cz) / skull.c ** 2];
      expect(Math.abs(dot3(normalize3(normal), normalize3(sub3(camera, p))))).toBeLessThan(1e-9);
    }
    expect(skullContour(skull, [0, 2, -3], 8)).toBeUndefined();
  });

  it('gives the rear z of the skull at a height', () => {
    expect(skullRearZ(skull, 2)).toBeCloseTo(-13, 9);
    expect(skullRearZ(skull, 2 + 9)).toBeUndefined();
    expect(skullRearZ(skull, 2 + 4.5)).toBeCloseTo(-3 - 10 * Math.sqrt(1 - .25), 9);
  });
});

// ---------- synthetic closed-loop case ----------

const { vertices: canonical, indices } = canonicalFace();
const W = faceWidth(canonical);
const IMAGE = { width: 960, height: 1280 };

// A smooth, known deformation of the canonical landmarks (up to about 1.1 cm, 7% of the face width).
function rawOffset(p: Vec3): Vec3 {
  const [x, y] = p;
  return [
    0.56 * Math.sin(0.30 * y + 0.5) + 0.40 * Math.tanh(x / 4),
    0.48 * Math.cos(0.25 * x) - 0.32,
    0.96 * Math.exp(-((y + 5) ** 2 + x * x) / 30) - 0.72 * Math.exp(-((y - 3) ** 2 + (x - 4) ** 2) / 20) + 0.24 * y / 8,
  ];
}
// Rigid motions of the head are indistinguishable from a motion of all cameras (gauge freedom), so the known
// deformation is made orthogonal to them: the best-fit translation + small rotation is removed from the offsets.
const truthLandmarks: Vec3[] = (() => {
  const offsets = canonical.map(rawOffset);
  const rigid = levenbergMarquardt(x => canonical.flatMap((p, i) => [
    offsets[i][0] - x[0] - (x[4] * p[2] - x[5] * p[1]),
    offsets[i][1] - x[1] - (x[5] * p[0] - x[3] * p[2]),
    offsets[i][2] - x[2] - (x[3] * p[1] - x[4] * p[0]),
  ]), [0, 0, 0, 0, 0, 0]).x;
  return canonical.map((p, i): Vec3 => [
    p[0] + offsets[i][0] - rigid[0] - (rigid[4] * p[2] - rigid[5] * p[1]),
    p[1] + offsets[i][1] - rigid[1] - (rigid[5] * p[0] - rigid[3] * p[2]),
    p[2] + offsets[i][2] - rigid[2] - (rigid[3] * p[1] - rigid[4] * p[0]),
  ]);
})();
const truthNormals = meshNormals(truthLandmarks, indices);
const truthSkull: Skull = (() => {
  const s = initialSkull(canonical);
  return { cy: s.cy, cz: s.cz + 0.5, a: s.a * 1.06, b: s.b * 0.95, c: s.c * 1.08 };
})();
const target: Vec3 = [0.4, 0.5, 0.5];

type Scene = { view: FitView; pose: Pose; intrinsics: Intrinsics; sdfSeconds: number };

function renderView(role: string, yawDeg: number, nominalYaw: number, pitch: number, roll: number, distance: number, f35: number, f35Given: number, status: 'exif' | 'prior', landmarkSigma: number, seed: number, fullFace: boolean): Scene {
  const intrinsics = intrinsicsFromFocal35(f35, IMAGE.width, IMAGE.height);
  const pose = poseFromYawPitch(yawDeg, pitch, distance, target, roll);
  const given = intrinsicsFromFocal35(f35Given, IMAGE.width, IMAGE.height, status, status === 'exif' ? 0.03 : 0.4);
  const { gauss } = rng(seed);
  const camera = cameraCenter(pose);
  const landmarks: Array<Vec2 | undefined> = truthLandmarks.map((p, i) => {
    const seen = fullFace || dot3(truthNormals[i], normalize3(sub3(camera, p))) > 0.35;
    if (!seen) return undefined;
    const [u, v] = project(intrinsics, pose, p);
    return [u + gauss() * landmarkSigma, v + gauss() * landmarkSigma];
  });
  // Mask = projected silhouette of the head proxy: skull ellipsoid union the convex hull of the face landmarks.
  const mask = new Uint8Array(IMAGE.width * IMAGE.height);
  const surface: Vec2[] = [];
  for (let i = 0; i <= 90; i++) for (let j = 0; j < 180; j++) {
    const phi = Math.PI * i / 90, theta = 2 * Math.PI * j / 180;
    const [u, v] = project(intrinsics, pose, [
      truthSkull.a * Math.sin(phi) * Math.cos(theta), truthSkull.cy + truthSkull.b * Math.cos(phi), truthSkull.cz + truthSkull.c * Math.sin(phi) * Math.sin(theta),
    ]);
    surface.push([u, v]);
  }
  fillConvex(mask, IMAGE.width, IMAGE.height, convexHull(surface));
  fillConvex(mask, IMAGE.width, IMAGE.height, convexHull(truthLandmarks.map(p => project(intrinsics, pose, p).slice(0, 2) as Vec2)));
  const started = performance.now();
  const sdf = signedDistanceField(mask, IMAGE.width, IMAGE.height);
  const sdfSeconds = (performance.now() - started) / 1000;
  return { view: { role, yawDeg: nominalYaw, ...IMAGE, intrinsics: given, landmarks, sdf }, pose, intrinsics, sdfSeconds };
}

function errors(result: ReturnType<typeof fitHead>, scenes: Scene[]) {
  const landmark = result.landmarks3D.map((p, i) => norm3(sub3(p, truthLandmarks[i])) / W);
  const rms = Math.sqrt(landmark.reduce((s, v) => s + v * v, 0) / landmark.length);
  const initial = Math.sqrt(canonical.reduce((s, p, i) => s + (norm3(sub3(p, truthLandmarks[i])) / W) ** 2, 0) / canonical.length);
  const poses = scenes.map((scene, v) => ({
    rotationDeg: rotationAngleDeg(result.poses[v].R, scene.pose.R),
    positionPct: norm3(sub3(cameraCenter(result.poses[v]), cameraCenter(scene.pose))) / norm3(sub3(cameraCenter(scene.pose), target)) * 100,
    focalPct: Math.abs(result.intrinsics[v].fx / scene.intrinsics.fx - 1) * 100,
  }));
  return { rms, max: Math.max(...landmark), initial, poses };
}

describe('fitHead', () => {
  it('recovers landmarks and poses from 3 perspective views (exif focal, 2% off)', () => {
    const scenes = [
      renderView('front', 0, 0, 2, 1.5, 55, 30, 30 * 1.02, 'exif', 0.5, 1, true),
      renderView('right', 87, 90, 3, -1, 58, 30, 30 * 0.98, 'exif', 1, 2, false),
      renderView('left', -93, -90, -2, 1, 53, 30, 30 * 1.02, 'exif', 1, 3, false),
    ];
    const result = fitHead({ views: scenes.map(s => s.view), canonical });
    const e = errors(result, scenes);
    console.log(`fitHead exif: landmark RMS ${(e.rms * 100).toFixed(2)} % of face width (initial ${(e.initial * 100).toFixed(2)} %, max ${(e.max * 100).toFixed(2)} %); `
      + e.poses.map((p, v) => `${scenes[v].view.role}: rot ${p.rotationDeg.toFixed(2)} deg, pos ${p.positionPct.toFixed(2)} %, focal ${p.focalPct.toFixed(2)} %`).join('; ')
      + `; skull a ${(result.skull.a / truthSkull.a).toFixed(3)} b ${(result.skull.b / truthSkull.b).toFixed(3)} c ${(result.skull.c / truthSkull.c).toFixed(3)} cy ${(result.skull.cy - truthSkull.cy).toFixed(2)} cz ${(result.skull.cz - truthSkull.cz).toFixed(2)}; `
      + `landmark px ${result.report.views.map(v => v.landmarkRmsPx.toFixed(2)).join('/')}, silhouette px ${result.report.views.map(v => v.silhouetteRmsPx.toFixed(2)).join('/')}; `
      + `${result.report.iterations} iterations, ${result.report.timeMs.toFixed(0)} ms (+ SDF ${scenes.map(s => s.sdfSeconds.toFixed(2)).join('/')} s)`);
    expect(e.initial).toBeGreaterThan(0.025);
    expect(e.rms).toBeLessThan(0.02);
    e.poses.forEach(p => {
      expect(p.rotationDeg).toBeLessThan(1);
      expect(p.focalPct).toBeLessThan(3); // EXIF was 2% off
      expect(p.positionPct).toBeLessThan(5);
    });
    expect(result.report.timeMs).toBeLessThan(3000);
    result.report.views.forEach(v => expect(v.landmarkRmsPx).toBeLessThan(2));
  });

  it('refines poses and keeps the focal within the prior when intrinsics are only a 50 mm prior', () => {
    const scenes = [
      renderView('front', 0, 0, 2, 1.5, 55, 42, 50, 'prior', 0.5, 4, true),
      renderView('right', 87, 90, 3, -1, 58, 38, 50, 'prior', 1, 5, false),
      renderView('left', -93, -90, -2, 1, 53, 58, 50, 'prior', 1, 6, false),
    ];
    const result = fitHead({ views: scenes.map(s => s.view), canonical });
    const e = errors(result, scenes);
    const initialFocalError = [50 / 42 - 1, 50 / 38 - 1, 50 / 58 - 1].map(v => Math.abs(v) * 100);
    console.log(`fitHead prior: landmark RMS ${(e.rms * 100).toFixed(2)} %, `
      + e.poses.map((p, v) => `${scenes[v].view.role}: rot ${p.rotationDeg.toFixed(2)} deg, pos ${p.positionPct.toFixed(2)} %, focal ${p.focalPct.toFixed(2)} % (prior ${initialFocalError[v].toFixed(1)} %)`).join('; ')
      + `; ${result.report.timeMs.toFixed(0)} ms`);
    result.intrinsics.forEach((intr, v) => {
      expect(intr.status).toBe('fitted');
      expect(intr.fx).toBeGreaterThanOrEqual(scenes[v].view.intrinsics.fx * Math.exp(-0.8) * 0.999);
      expect(intr.fx).toBeLessThanOrEqual(scenes[v].view.intrinsics.fx * Math.exp(0.8) * 1.001);
    });
    expect(e.rms).toBeLessThan(0.03);
    e.poses.forEach((p, v) => {
      expect(p.rotationDeg).toBeLessThan(2);
      expect(p.focalPct).toBeLessThan(initialFocalError[v] / 3); // the fit moves the focal at least 3x closer than the 50 mm prior
    });
  });

  it('tolerates noisier landmarks and gross outliers, and profile views without landmarks', () => {
    const noisy = [
      renderView('front', 0, 0, 2, 1.5, 55, 30, 30, 'exif', 1, 7, true),
      renderView('right', 87, 90, 3, -1, 58, 30, 30, 'exif', 2, 8, false),
      renderView('left', -93, -90, -2, 1, 53, 30, 30, 'exif', 2, 9, false),
    ];
    // 5% of the front landmarks are grossly wrong (30 px).
    noisy[0].view.landmarks = Array.from(noisy[0].view.landmarks!).map((p, i) => i % 20 === 0 && p ? [p[0] + 30, p[1] - 30] as Vec2 : p);
    const noisyResult = fitHead({ views: noisy.map(s => s.view), canonical });
    const noisyErrors = errors(noisyResult, noisy);
    console.log(`fitHead noisy + outliers: landmark RMS ${(noisyErrors.rms * 100).toFixed(2)} %, rot ${noisyErrors.poses.map(p => p.rotationDeg.toFixed(2)).join('/')} deg, ${noisyResult.report.timeMs.toFixed(0)} ms`);
    expect(noisyErrors.rms).toBeLessThan(0.02);
    noisyErrors.poses.forEach(p => expect(p.rotationDeg).toBeLessThan(2));

    const silhouetteOnly = [
      renderView('front', 0, 0, 2, 1.5, 55, 30, 30, 'exif', 0.5, 10, true),
      renderView('right', 87, 90, 3, -1, 58, 30, 30, 'exif', 1, 11, false),
      renderView('left', -93, -90, -2, 1, 53, 30, 30, 'exif', 1, 12, false),
    ];
    silhouetteOnly[1].view.landmarks = undefined;
    silhouetteOnly[2].view.landmarks = undefined;
    const silhouetteResult = fitHead({ views: silhouetteOnly.map(s => s.view), canonical });
    const silhouetteErrors = errors(silhouetteResult, silhouetteOnly);
    console.log(`fitHead silhouette-only profiles: landmark RMS ${(silhouetteErrors.rms * 100).toFixed(2)} %, rot ${silhouetteErrors.poses.map(p => p.rotationDeg.toFixed(2)).join('/')} deg, silhouette px ${silhouetteResult.report.views.map(v => v.silhouetteRmsPx.toFixed(2)).join('/')}`);
    expect(silhouetteResult.landmarks3D.every(p => p.every(Number.isFinite))).toBe(true);
    // Without landmarks the profile yaw is not observable from the skull contour: the views stay near their
    // nominal pose (within the 8 degree prior), and the face is still recovered from the front view.
    expect(silhouetteErrors.rms).toBeLessThan(0.03);
    expect(silhouetteErrors.poses[0].rotationDeg).toBeLessThan(3);
    expect(silhouetteErrors.poses[1].rotationDeg).toBeLessThan(8);
    expect(silhouetteErrors.poses[2].rotationDeg).toBeLessThan(8);
  });
});
