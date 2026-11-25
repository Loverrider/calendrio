import { describe, expect, it } from 'vitest';
import { intrinsicsFromFocal35, poseFromYawPitch, project, type Vec3 } from './camera';
import { crownTopRayY, profileSilhouetteEdgeZ, type RowBounds } from './silhouette';

function buildMaskFromSpan(width: number, height: number, rowSpan: (row: number) => [number, number, number] | undefined) {
  const mask = new Uint8Array(width * height);
  const rows: Array<RowBounds | undefined> = new Array(height).fill(undefined);
  for (let r = 0; r < height; r++) {
    const span = rowSpan(r);
    if (!span) continue;
    const [leftCol, rightCol, label] = span;
    const x0 = Math.max(0, Math.min(width - 1, Math.round(leftCol)));
    const x1 = Math.max(x0, Math.min(width - 1, Math.round(rightCol)));
    for (let x = x0; x <= x1; x++) mask[r * width + x] = label;
    rows[r] = { left: x0 / width, right: x1 / width };
  }
  const rowAt = (yNorm: number) => rows[Math.max(0, Math.min(height - 1, Math.round(yNorm * height)))];
  return { mask, rowAt };
}

describe('profileSilhouetteEdgeZ', () => {
  const width = 960;
  const height = 1280;
  const target: Vec3 = [0, 0.67, -0.03];

  it.each([
    { label: 'studio 50mm', f35: 50, distance: 11.1 },
    { label: 'phone 26mm', f35: 26, distance: 4.18 },
  ])('recovers rear and front z on x = 0 for right and left views ($label)', ({ f35, distance }) => {
    const intrinsics = intrinsicsFromFocal35(f35, width, height);
    const rearTruth: Vec3 = [0, 0.70, -0.68];
    const throatTruth: Vec3 = [0, -0.19, 0.14];

    for (const [direction, yaw] of [[1, 91.5], [-1, -88.5]] as const) {
      const pose = poseFromYawPitch(yaw, 1.2, distance, target, -0.8);
      const [uRear, vRear] = project(intrinsics, pose, rearTruth);
      const [uThroat, vThroat] = project(intrinsics, pose, throatTruth);

      const { mask, rowAt } = buildMaskFromSpan(width, height, row => {
        if (Math.abs(row - vRear) <= 4) {
          return direction === 1 ? [uRear, uRear + 120, 1] : [uRear - 120, uRear, 1];
        }
        if (Math.abs(row - vThroat) <= 4) {
          return direction === 1 ? [uThroat - 80, uThroat, 2] : [uThroat, uThroat + 80, 2];
        }
        return undefined;
      });

      const rear = profileSilhouetteEdgeZ({
        pose, intrinsics, width, height, mask, maskWidth: width, maskHeight: height,
        rowAt, direction, y: rearTruth[1], frontSide: false, probeZ: rearTruth[2],
      });
      expect(rear).toBeDefined();
      expect(rear!.z).toBeCloseTo(rearTruth[2], 2);
      expect(Math.abs(rear!.z - rearTruth[2])).toBeLessThan(0.005);
      expect(rear!.hair).toBe(true);

      const throat = profileSilhouetteEdgeZ({
        pose, intrinsics, width, height, mask, maskWidth: width, maskHeight: height,
        rowAt, direction, y: throatTruth[1], frontSide: true, probeZ: throatTruth[2],
      });
      expect(throat).toBeDefined();
      expect(Math.abs(throat!.z - throatTruth[2])).toBeLessThan(0.005);
      expect(throat!.hair).toBe(false);
    }
  });

  it('finds inward foreground label when the averaged edge rounds 1 px outside the mask', () => {
    const intrinsics = intrinsicsFromFocal35(26, width, height);
    const pose = poseFromYawPitch(90, 0, 4.2, target);
    const pt: Vec3 = [0, 0.70, -0.68];
    const [uPt, vPt] = project(intrinsics, pose, pt);
    const colStart = Math.round(uPt) + 1; // 1 px inward from averaged edge
    const rowIdx = Math.round(vPt);
    const mask = new Uint8Array(width * height);
    for (let x = colStart; x <= colStart + 80; x++) mask[rowIdx * width + x] = 1;

    const hit = profileSilhouetteEdgeZ({
      pose, intrinsics, width, height, mask, maskWidth: width, maskHeight: height,
      rowAt: () => ({ left: Math.round(uPt) / width, right: (colStart + 80) / width }),
      direction: 1, y: pt[1], frontSide: false, probeZ: pt[2],
    });
    expect(hit).toBeDefined();
    expect(hit!.hair).toBe(true);
  });

  it('returns undefined when row is missing, probe is behind camera, or ray is parallel to x = 0', () => {
    const intrinsics = intrinsicsFromFocal35(50, width, height);
    const frontPose = poseFromYawPitch(0, 0, 5, target);
    const mask = new Uint8Array(100 * 100).fill(3);
    // Front camera optical axis is along -Z, so ray.direction[0] near centre is ~0 (parallel to x = 0).
    expect(profileSilhouetteEdgeZ({
      pose: frontPose, intrinsics, width, height, mask, maskWidth: 100, maskHeight: 100,
      rowAt: () => ({ left: 0.4999, right: 0.5001 }), direction: 1, y: 0.67, frontSide: false, probeZ: 0,
    })).toBeUndefined();

    const rightPose = poseFromYawPitch(90, 0, 5, target);
    expect(profileSilhouetteEdgeZ({
      pose: rightPose, intrinsics, width, height, mask, maskWidth: 100, maskHeight: 100,
      rowAt: () => undefined, direction: 1, y: 0.67, frontSide: false, probeZ: -0.3,
    })).toBeUndefined();

    // Probe behind the camera (x = -10 when camera is at x = -5 looking +X -> behind camera).
    expect(profileSilhouetteEdgeZ({
      pose: rightPose, intrinsics, width, height, mask, maskWidth: 100, maskHeight: 100,
      rowAt: () => ({ left: 0.2, right: 0.8 }), direction: 1, y: 0.67, frontSide: false, probeZ: -100,
    })).toBeDefined(); // [0, 0.67, -100] is still z_cam > 0 because right camera looks along +X!

    // Camera placed at x = 0 looking +Z: [0, 0, -10] is behind it.
    expect(profileSilhouetteEdgeZ({
      pose: frontPose, intrinsics, width, height, mask, maskWidth: 100, maskHeight: 100,
      rowAt: () => ({ left: 0.2, right: 0.8 }), direction: 1, y: 0.67, frontSide: false, probeZ: 20,
    })).toBeUndefined();
  });
});

describe('crownTopRayY', () => {
  const width = 960;
  const height = 1280;

  it('recovers crown y on z = crownZ in wide-angle perspective with an off-centre head', () => {
    const intrinsics = intrinsicsFromFocal35(26, width, height);
    const pose = poseFromYawPitch(2.5, -1.5, 4.18, [0.05, 0.67, -0.03], 1.2);
    const crownTruth: Vec3 = [0.04, 1.40, -0.15];
    const [uCrown, vCrown] = project(intrinsics, pose, crownTruth);
    const topNorm = vCrown / height;

    const { mask, rowAt } = buildMaskFromSpan(width, height, row => {
      if (row >= Math.round(vCrown) && row <= Math.round(vCrown) + 30) {
        return [uCrown - 60, uCrown + 60, 1];
      }
      return undefined;
    });

    const hit = crownTopRayY({
      pose, intrinsics, width, height, mask, maskWidth: width, maskHeight: height,
      topNorm, rowAt, crownZ: crownTruth[2],
    });
    expect(hit).toBeDefined();
    expect(Math.abs(hit!.y - crownTruth[1])).toBeLessThan(0.005);
    expect(hit!.hair).toBe(true);
  });

  it('classifies skin-topped crown as hair: false and rejects invalid topNorm or crown behind camera', () => {
    const intrinsics = intrinsicsFromFocal35(50, width, height);
    const pose = poseFromYawPitch(0, 0, 5, [0, 0.67, 0]);
    const topNorm = 0.35;
    const { mask, rowAt } = buildMaskFromSpan(width, height, row => (
      row >= Math.round(topNorm * height) && row <= Math.round(topNorm * height) + 20 ? [400, 560, 3] : undefined
    ));
    const skinHit = crownTopRayY({
      pose, intrinsics, width, height, mask, maskWidth: width, maskHeight: height,
      topNorm, rowAt, crownZ: 0,
    });
    expect(skinHit).toBeDefined();
    expect(skinHit!.hair).toBe(false);

    expect(crownTopRayY({
      pose, intrinsics, width, height, mask, maskWidth: width, maskHeight: height,
      topNorm: -0.05, rowAt, crownZ: 0,
    })).toBeUndefined();
    expect(crownTopRayY({
      pose, intrinsics, width, height, mask, maskWidth: width, maskHeight: height,
      topNorm, rowAt, crownZ: 20, // behind camera at z = 5
    })).toBeUndefined();
  });
});
