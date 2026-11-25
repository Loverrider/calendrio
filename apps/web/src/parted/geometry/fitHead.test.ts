import { describe, expect, it } from 'vitest';
import {
  cameraCenter, dot3, intrinsicsFromFocal35, mul3, norm3, normalize3, poseFromYawPitch, project, rotationAngleDeg, rotationFromVector, sub3, yawPitchFromPose,
  type Intrinsics, type Pose, type Vec2, type Vec3,
} from './camera';
import {
  distanceTransform, fitHead, initialSkull, sampleField, signedDistanceField, silhouetteResidual, skullContour, skullRearZ,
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

type Scene = { view: FitView; pose: Pose; intrinsics: Intrinsics; sdfSeconds: number; labels: Uint8Array };

function renderView(role: string, yawDeg: number, nominalYaw: number, pitch: number, roll: number, distance: number, f35: number, f35Given: number, status: 'exif' | 'prior', landmarkSigma: number, seed: number, fullFace: boolean, hairInflation = 0): Scene {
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
  // Optional hair volume: an inflated skull around the head, labelled 1 (hair); the head silhouette is skin (3).
  const labels = new Uint8Array(mask.length);
  if (hairInflation > 0) {
    const outer = new Uint8Array(mask.length);
    const inflated: Vec2[] = surface.map((_, k) => {
      const i = Math.floor(k / 180), j = k % 180;
      const phi = Math.PI * i / 90, theta = 2 * Math.PI * j / 180;
      return project(intrinsics, pose, [
        (1 + hairInflation) * truthSkull.a * Math.sin(phi) * Math.cos(theta), truthSkull.cy + (1 + hairInflation) * truthSkull.b * Math.cos(phi),
        truthSkull.cz + (1 + hairInflation) * truthSkull.c * Math.sin(phi) * Math.sin(theta),
      ]).slice(0, 2) as Vec2;
    });
    fillConvex(outer, IMAGE.width, IMAGE.height, convexHull(inflated));
    for (let i = 0; i < labels.length; i++) labels[i] = mask[i] ? 3 : outer[i] ? 1 : 0;
  } else {
    labels.set(mask);
  }
  const started = performance.now();
  const sdf = hairInflation > 0
    ? signedDistanceField(labels, IMAGE.width, IMAGE.height, value => value > 0, value => value === 2 || value === 3)
    : signedDistanceField(mask, IMAGE.width, IMAGE.height);
  const sdfSeconds = (performance.now() - started) / 1000;
  return { view: { role, yawDeg: nominalYaw, ...IMAGE, intrinsics: given, landmarks, sdf }, pose, intrinsics, sdfSeconds, labels };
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

  it('keeps the skull out of the hair volume: one-sided residual where the boundary is hair', () => {
    const views = () => [
      renderView('front', 0, 0, 2, 1.5, 55, 30, 30, 'exif', 0.5, 21, true, 0.15),
      renderView('right', 87, 90, 3, -1, 58, 30, 30, 'exif', 1, 22, false, 0.15),
      renderView('left', -93, -90, -2, 1, 53, 30, 30, 'exif', 1, 23, false, 0.15),
    ];
    const oneSided = views();
    const twoSided = views().map(scene => ({ ...scene, view: { ...scene.view, sdf: { ...scene.view.sdf!, skin: undefined } } }));
    const withSkin = fitHead({ views: oneSided.map(s => s.view), canonical });
    const withoutSkin = fitHead({ views: twoSided.map(s => s.view), canonical });
    const ratio = (skull: Skull) => ({ a: skull.a / truthSkull.a, b: skull.b / truthSkull.b, c: skull.c / truthSkull.c });
    console.log(`skull in a 15% hair volume, ratio to truth: one-sided ${JSON.stringify(ratio(withSkin.skull))}, two-sided ${JSON.stringify(ratio(withoutSkin.skull))}`);
    // Two-sided: the skull is dragged out towards the hair silhouette. One-sided: it stays near the real skull.
    const volume = (skull: Skull) => skull.a * skull.b * skull.c / (truthSkull.a * truthSkull.b * truthSkull.c);
    expect(volume(withoutSkin.skull)).toBeGreaterThan(1.12);
    expect(volume(withSkin.skull)).toBeLessThan(1.08);
    expect(volume(withSkin.skull)).toBeLessThan(volume(withoutSkin.skull) - 0.05);
    // The face is unaffected.
    expect(errors(withSkin, oneSided).rms).toBeLessThan(0.02);
  });
});

describe('silhouette residual and skin flags', () => {
  it('is one-sided at every boundary (hair or skin) when the field carries skin flags', () => {
    // 60x60 mask: left half of the blob is skin (3), right half hair (1); blob = columns 15..44, rows 15..44.
    const size = 60;
    const labels = new Uint8Array(size * size);
    for (let y = 15; y < 45; y++) for (let x = 15; x < 45; x++) labels[y * size + x] = x < 30 ? 3 : 1;
    const field = signedDistanceField(labels, size, size, value => value > 0, value => value === 2 || value === 3);
    // Skin side (left edge at u = 15): inside is free as well (the facial surface and the neck lie outside the skull), outside is penalised.
    expect(silhouetteResidual(field, 20, 30)).toBe(0);
    expect(silhouetteResidual(field, 10, 30)).toBeCloseTo(-5, 0);
    // Hair side (right edge at u = 45): inside is free (no penalty), outside is penalised like the signed distance.
    expect(silhouetteResidual(field, 40, 30)).toBe(0);
    expect(silhouetteResidual(field, 50, 30)).toBeCloseTo(-5, 0);
    // Without skin flags the plain signed distance is kept (two-sided).
    const plain = signedDistanceField(labels, size, size);
    expect(silhouetteResidual(plain, 40, 30)).toBeCloseTo(5, 0);
  });
});

// ---------- regression: the true pose must be a minimum of the objective ----------
// A head proxy as in a photo, for silhouette-only profile views: the silhouette is the skull ellipsoid dilated by a hair halo (8% of the
// face width) over the upper and rear part (label 1); below the ear line (cheek, jaw, ear, nape) it is skin (label 3) and extends 30%
// of the face width beyond the skull, and the face and a neck are skin as well. So the mask edge is hair on the upper/rear side and skin
// along the facial profile and the neck, centimetres away from any skull boundary.
function renderHairProxy(role: string, nominalYaw: number, pose: Pose, intrinsics: Intrinsics, withLandmarks: boolean): FitView {
  const { width, height } = IMAGE;
  const forehead = truthLandmarks[10][1], chin = truthLandmarks[152][1];
  const dilated = (halo: number, phi: number, theta: number): Vec3 => [
    (truthSkull.a + halo) * Math.sin(phi) * Math.cos(theta), truthSkull.cy + (truthSkull.b + halo) * Math.cos(phi),
    truthSkull.cz + (truthSkull.c + halo) * Math.sin(phi) * Math.sin(theta),
  ];
  const screen = (p: Vec3) => project(intrinsics, pose, p).slice(0, 2) as Vec2;
  const hairPoints: Vec2[] = [], lowerPoints: Vec2[] = [], neckPoints: Vec2[] = [];
  for (let i = 0; i <= 90; i++) for (let j = 0; j < 180; j++) {
    const phi = Math.PI * i / 90, theta = 2 * Math.PI * j / 180;
    const p = dilated(0, phi, theta);
    if (p[1] < truthSkull.cy - .2 * truthSkull.b || (p[2] > truthSkull.cz && p[1] < forehead)) lowerPoints.push(screen(dilated(.3 * W, phi, theta)));
    else hairPoints.push(screen(dilated(.08 * W, phi, theta)));
  }
  for (const y of [chin + .1 * (forehead - chin), chin - 1.1 * W]) for (let j = 0; j < 72; j++) {
    const theta = 2 * Math.PI * j / 72;
    neckPoints.push(screen([.38 * W * Math.cos(theta), y, truthSkull.cz + .1 * truthSkull.c + .38 * W * Math.sin(theta)]));
  }
  const hair = new Uint8Array(width * height), lower = new Uint8Array(width * height), neck = new Uint8Array(width * height), face = new Uint8Array(width * height);
  fillConvex(hair, width, height, convexHull(hairPoints));
  fillConvex(lower, width, height, convexHull(lowerPoints));
  fillConvex(neck, width, height, convexHull(neckPoints));
  fillConvex(face, width, height, convexHull(truthLandmarks.map(screen)));
  const labels = new Uint8Array(width * height);
  for (let i = 0; i < labels.length; i++) labels[i] = face[i] || lower[i] ? 3 : neck[i] ? 2 : hair[i] ? 1 : 0;
  const sdf = signedDistanceField(labels, width, height, value => value > 0, value => value === 2 || value === 3);
  const given = { ...intrinsics, status: 'exif' as const, sigmaRel: .03 };
  if (withLandmarks) return { role, yawDeg: nominalYaw, width, height, intrinsics: given, landmarks: truthLandmarks.map(screen), sdf, initialPose: pose };
  return { role, yawDeg: nominalYaw, width, height, intrinsics: given, sdf, initialPose: pose };
}

describe('objective minimum', () => {
  it('does not prefer the same poses pitched by +-20 degrees over the true poses (skin edges are not skull boundaries)', () => {
    const intrinsics = intrinsicsFromFocal35(30, IMAGE.width, IMAGE.height);
    const cost = (pitch: number) => {
      const views = [
        renderHairProxy('front', 0, poseFromYawPitch(0, 0, 55, target), intrinsics, true),
        renderHairProxy('right', 90, poseFromYawPitch(90, pitch, 55, target), intrinsics, false),
        renderHairProxy('left', -90, poseFromYawPitch(-90, pitch, 55, target), intrinsics, false),
      ];
      // The true pose is the initial pose of every run and the rotation is frozen by a 0.5 degree prior: the runs differ only in the
      // pitch of the two profile cameras, and the cost is what the optimiser can reach with everything else free.
      const result = fitHead({ views, canonical, rotationPriorSigmaDeg: .5, silhouetteRotationPriorSigmaDeg: .5, silhouettePitchRollPriorSigmaDeg: .5 });
      return result.report.cost;
    };
    const truth = cost(0), up = cost(20), down = cost(-20);
    // With a one-sided contour the silhouette term cannot prefer a pose (the skull contour only has to stay inside the silhouette), so
    // the cost is a plateau and the true pose must be a minimum up to 1%. A two-sided residual on skin edges fails this: the
    // contour is pulled towards the neck, jaw and facial skin edges and the cost is 2x higher at the true pose than at +20 degrees.
    const message = `cost at truth ${truth}, pitch +20: ${up}, pitch -20: ${down}`;
    expect(truth, message).toBeLessThan(up * 1.01);
    expect(truth, message).toBeLessThan(down * 1.01);
  }, 120000);
});

describe('rotation increment axes', () => {
  it('omega_x is the pitch, omega_y the yaw and omega_z the roll of a level profile view (the axes of the per-axis prior)', () => {
    const pose = poseFromYawPitch(90, 0, 55, target);
    const turned = (omega: Vec3): Pose => ({ R: mul3(rotationFromVector(omega), pose.R), t: pose.t });
    const base = yawPitchFromPose(pose, target);
    const delta = (omega: Vec3) => {
      const q = yawPitchFromPose(turned(omega), target);
      return { yaw: q.yawDeg - base.yawDeg, pitch: q.pitchDeg - base.pitchDeg, roll: q.rollDeg - base.rollDeg };
    };
    const five = 5 * Math.PI / 180;
    const y = delta([0, five, 0]), x = delta([five, 0, 0]), z = delta([0, 0, five]);
    // The camera centre is -R^T t, so a camera-frame turn also moves the centre; what matters is which angle moves most.
    expect(Math.abs(y.yaw)).toBeGreaterThan(4);
    expect(Math.abs(y.pitch)).toBeLessThan(.5);
    expect(Math.abs(x.pitch)).toBeGreaterThan(4);
    expect(Math.abs(x.yaw)).toBeLessThan(.5);
    expect(Math.abs(z.roll)).toBeGreaterThan(4);
    expect(Math.abs(z.yaw)).toBeLessThan(.5);
    expect(Math.abs(z.pitch)).toBeLessThan(.5);
  });
});
