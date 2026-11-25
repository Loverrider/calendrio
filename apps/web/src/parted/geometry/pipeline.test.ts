import { describe, expect, it } from 'vitest';
import {
  cameraCenter, intrinsicsFromFocal35, mulVec3, norm3, poseFromYawPitch, project, rotationFromVector, scale3, add3, sub3,
  type Vec2, type Vec3,
} from './camera';
import { initialSkull } from './fitHead';
import { profileAnchors, runGeometry, type PipelineView } from './pipeline';
import { canonicalFace, convexHull, faceWidth, fillConvex, rng } from './testSupport';

const { vertices: canonical } = canonicalFace();
const W = faceWidth(canonical);
const size = { width: 960, height: 1280 };
const TRUE_MPU = 0.01; // the canonical model is in centimetres

describe('runGeometry', () => {
  it('places the fit into the reference frame: landmarks, cameras, skull and metric scale', () => {
    // Reference frame (stands for the v1 frame): canonical scaled to a unit of 17.67 cm, shifted, with a small tilt.
    const scale = 1 / 17.665, R = rotationFromVector([0.04, -0.03, 0.05]), shift: Vec3 = [0.01, 0.62, -0.1];
    const toReference = (p: Vec3): Vec3 => add3(scale3(mulVec3(R, p), scale), shift);
    const reference = canonical.map(toReference);
    const skull = initialSkull(canonical);
    const { gauss } = rng(3);
    const target: Vec3 = [0.2, 0.4, 0.5];
    const intrinsics = intrinsicsFromFocal35(35, size.width, size.height);
    const mkView = (role: PipelineView['role'], yaw: number, distance: number, withLandmarks: boolean): PipelineView & { pose: ReturnType<typeof poseFromYawPitch> } => {
      const pose = poseFromYawPitch(yaw, 1, distance, target, 0.5);
      const mask = new Uint8Array(size.width * size.height);
      const surface: Vec2[] = [];
      for (let i = 0; i <= 60; i++) for (let j = 0; j < 120; j++) {
        const phi = Math.PI * i / 60, theta = 2 * Math.PI * j / 120;
        surface.push(project(intrinsics, pose, [skull.a * Math.sin(phi) * Math.cos(theta), skull.cy + skull.b * Math.cos(phi), skull.cz + skull.c * Math.sin(phi) * Math.sin(theta)]).slice(0, 2) as Vec2);
      }
      fillConvex(mask, size.width, size.height, convexHull(surface));
      fillConvex(mask, size.width, size.height, convexHull(canonical.map(p => project(intrinsics, pose, p).slice(0, 2) as Vec2)));
      const labels = mask.map(value => value ? 3 : 0);
      const view: PipelineView & { pose: typeof pose } = {
        role, yawDeg: role === 'front' ? 0 : role === 'right' ? 90 : -90, ...size, intrinsics: { ...intrinsics, status: 'exif', sigmaRel: 0.03 },
        labels, labelWidth: size.width, labelHeight: size.height, pose,
      };
      if (withLandmarks) {
        // 468 canonical landmarks + iris centre and ring (circles of 11.7 mm in the eye-corner plane).
        const land: Vec2[] = canonical.map(p => { const q = project(intrinsics, pose, p); return [q[0] + gauss() * .4, q[1] + gauss() * .4]; });
        const radius = 0.0117 / TRUE_MPU / 2;
        for (const [c0, c1] of [[33, 133], [362, 263]]) {
          const a = canonical[c0], b = canonical[c1];
          const centre: Vec3 = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2];
          for (const point of [centre, ...[[1, 0], [0, 1], [-1, 0], [0, -1]].map(([dx, dy]): Vec3 => [centre[0] + dx * radius, centre[1] + dy * radius, centre[2]])]) {
            const q = project(intrinsics, pose, point);
            land.push([q[0] + gauss() * .4, q[1] + gauss() * .4]);
          }
        }
        view.landmarks = land;
      } else {
        const nose = project(intrinsics, pose, canonical[1]);
        view.noseAnchor = [nose[0] + 15, nose[1] - 10];
      }
      return view;
    };
    const views = [mkView('front', 0, 55, true), mkView('right', 88, 58, false), mkView('left', -92, 53, false)];
    const result = runGeometry({ views, canonical, reference });
    const error = Math.sqrt(result.landmarks.reduce((sum, p, i) => sum + norm3(sub3(p, reference[i])) ** 2, 0) / 468) / (W * scale);
    console.log(`pipeline: landmark RMS in reference frame ${(error * 100).toFixed(2)} % of face width, similarity scale ${result.similarity.scale.toFixed(5)} (expected ${scale.toFixed(5)}), `
      + `rotation ${result.similarity.rotationDeg.toFixed(2)} deg, metersPerUnit ${result.scale!.metersPerUnit.toFixed(4)} (expected ${(TRUE_MPU / scale).toFixed(4)}), `
      + `fit ${result.timings.fitMs.toFixed(0)} ms, fields ${result.timings.fieldMs.toFixed(0)} ms`);
    expect(error).toBeLessThan(0.02);
    expect(Math.abs(result.similarity.scale / scale - 1)).toBeLessThan(0.03);
    // The cameras live in the reference frame: they must project the reference landmarks onto the same pixels as the truth does.
    const front = views[0];
    const estimated = result.poses[0];
    const sample = [1, 152, 10, 234, 454, 33, 263];
    for (const i of sample) {
      const truth = project(intrinsics, front.pose, canonical[i]);
      const placed = project(result.intrinsics[0], estimated, reference[i]);
      expect(Math.hypot(truth[0] - placed[0], truth[1] - placed[1])).toBeLessThan(6);
    }
    // Camera centres in the reference frame are close to where they should be.
    views.forEach((view, v) => {
      const expected = toReference(cameraCenter(view.pose));
      const relative = norm3(sub3(cameraCenter(result.poses[v]), expected)) / norm3(sub3(expected, toReference(target)));
      console.log(`pipeline camera ${view.role}: position error ${(relative * 100).toFixed(2)} % of distance`);
      // The front camera is pinned by 468 landmarks. A profile camera only has the silhouette and the nose-chin line:
      // its azimuth is weakly observable and stays within the 8 degree prior of the nominal +-90 (up to 14% of the distance).
      expect(relative).toBeLessThan(view.role === 'front' ? 0.02 : 0.2);
    });
    // Metric scale: the iris gives 0.0117 m per iris diameter, so metres per reference unit = TRUE_MPU / scale.
    expect(Math.abs(result.scale!.metersPerUnit / (TRUE_MPU / scale) - 1)).toBeLessThan(0.06);
    const [low, high] = result.scale!.interval;
    expect(low).toBeLessThan(TRUE_MPU / scale);
    expect(high).toBeGreaterThan(TRUE_MPU / scale);
    expect(result.skull.b).toBeGreaterThan(0);
    expect(profileAnchors.every(index => index < 468)).toBe(true);
  });
});
