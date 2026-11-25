// Perspective unprojection of head silhouettes (profile rear/throat edges and front crown top) using the fitted v2 cameras.
import { pixelRay, project, type Intrinsics, type Pose } from './camera';

export type RowBounds = { left: number; right: number };

const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value));

export type ProfileSilhouetteParams = {
  pose: Pose;
  intrinsics: Intrinsics;
  width: number;
  height: number;
  mask: Uint8Array;
  maskWidth: number;
  maskHeight: number;
  rowAt: (yNorm: number) => RowBounds | undefined;
  direction: 1 | -1;
  y: number;
  frontSide: boolean;
  probeZ: number;
};

export type ProfileSilhouetteHit = { z: number; hair: boolean };

/** Unproject the front or rear silhouette edge at height `y` onto the symmetry plane x = 0. */
export function profileSilhouetteEdgeZ(params: ProfileSilhouetteParams): ProfileSilhouetteHit | undefined {
  const { pose, intrinsics, width, height, mask, maskWidth, maskHeight, rowAt, direction, y, frontSide, probeZ } = params;
  const [, v, depth] = project(intrinsics, pose, [0, y, probeZ]);
  if (!(depth > 0) || !Number.isFinite(v)) return undefined;
  const row = rowAt(v / height);
  if (!row) return undefined;
  const useRight = frontSide === (direction === 1);
  const edgeNorm = useRight ? row.right : row.left;
  const u = edgeNorm * width;
  const ray = pixelRay(intrinsics, pose, u, v);
  if (Math.abs(ray.direction[0]) < 1e-3) return undefined;
  const s = -ray.origin[0] / ray.direction[0];
  if (!(s > 0)) return undefined;
  const z = ray.origin[2] + s * ray.direction[2];

  const rowIdx = clamp(Math.round(v / height * maskHeight), 0, maskHeight - 1);
  const edgeCol = clamp(Math.round(edgeNorm * maskWidth), 0, maskWidth - 1);
  const inward = useRight ? -1 : 1;
  let hair = false;
  for (let step = 0; step <= 3; step++) {
    const col = clamp(edgeCol + inward * step, 0, maskWidth - 1);
    const label = mask[rowIdx * maskWidth + col];
    if (label >= 1 && label <= 3) {
      hair = label === 1;
      break;
    }
  }
  return { z, hair };
}

export type CrownTopParams = {
  pose: Pose;
  intrinsics: Intrinsics;
  width: number;
  height: number;
  mask: Uint8Array;
  maskWidth: number;
  maskHeight: number;
  topNorm: number;
  rowAt: (yNorm: number) => RowBounds | undefined;
  crownZ: number;
};

export type CrownTopHit = { y: number; hair: boolean };

/** Unproject the crown top of the front silhouette onto the plane z = `crownZ`. */
export function crownTopRayY(params: CrownTopParams): CrownTopHit | undefined {
  const { pose, intrinsics, width, height, mask, maskWidth, maskHeight, topNorm, rowAt, crownZ } = params;
  if (!(topNorm >= 0 && topNorm < 1)) return undefined;
  const v = topNorm * height;
  const nearRow = rowAt(Math.min(1, topNorm + 0.015));
  const u = nearRow ? (nearRow.left + nearRow.right) / 2 * width : intrinsics.cx;
  const ray = pixelRay(intrinsics, pose, u, v);
  if (Math.abs(ray.direction[2]) < 1e-3) return undefined;
  const s = (crownZ - ray.origin[2]) / ray.direction[2];
  if (!(s > 0)) return undefined;
  const y = ray.origin[1] + s * ray.direction[1];

  const rowStart = clamp(Math.round(topNorm * maskHeight), 0, maskHeight - 1);
  const rowEnd = Math.min(maskHeight - 1, rowStart + 3);
  let hairCount = 0;
  let skinCount = 0;
  for (let r = rowStart; r <= rowEnd; r++) {
    for (let c = 0; c < maskWidth; c++) {
      const label = mask[r * maskWidth + c];
      if (label === 1) hairCount++;
      else if (label === 2 || label === 3) skinCount++;
    }
  }
  return { y, hair: hairCount > skinCount };
}
