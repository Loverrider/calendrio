import { Matrix4 } from 'three';

export type Vec3 = [number, number, number];
export type AnatomicalAxis = 'sagittal' | 'coronal' | 'axial';

/**
 * Contract (ARCHITECTURE.md section 2): canonical frame is LPS mm (+x Left, +y Posterior, +z Superior).
 * Viewer mapping applied once on the root group:
 *   x_three = x_L,  y_three = z_S,  z_three = -y_P
 * so Superior is up on screen and Anterior (-y_LPS) is +z_three, i.e. toward the default camera.
 * The matrix is a proper rotation (det = +1), so triangle winding is preserved.
 */
export const LPS_TO_THREE_ROWS: readonly (readonly number[])[] = [
  [1, 0, 0, 0],
  [0, 0, 1, 0],
  [0, -1, 0, 0],
  [0, 0, 0, 1],
];

export function lpsToThreeMatrix(): Matrix4 {
  const r = LPS_TO_THREE_ROWS;
  return new Matrix4().set(
    r[0][0], r[0][1], r[0][2], r[0][3],
    r[1][0], r[1][1], r[1][2], r[1][3],
    r[2][0], r[2][1], r[2][2], r[2][3],
    r[3][0], r[3][1], r[3][2], r[3][3],
  );
}

export function lpsToThree(p: readonly number[]): Vec3 {
  return [p[0], p[2], -p[1]];
}

export function threeToLps(p: readonly number[]): Vec3 {
  return [p[0], -p[2], p[1]];
}

/** Index of the LPS coordinate that an anatomical plane is perpendicular to. */
export const AXIS_LPS_INDEX: Record<AnatomicalAxis, 0 | 1 | 2> = {
  sagittal: 0, // x: Left(+)/Right(-)
  coronal: 1, // y: Posterior(+)/Anterior(-)
  axial: 2, // z: Superior(+)/Inferior(-)
};

export const AXIS_LABEL: Record<AnatomicalAxis, string> = {
  sagittal: 'Sagittal (x, + = Left)',
  coronal: 'Coronal (y, + = Posterior)',
  axial: 'Axial (z, + = Superior)',
};

export interface PlaneThree {
  normal: Vec3;
  constant: number;
}

/**
 * Clipping plane in three.js world space for an anatomical plane located at `positionMm` along the
 * corresponding LPS axis. three.js keeps points where normal . p + constant >= 0.
 * Default keeps the side with smaller LPS coordinate (flip=true keeps the other side).
 *   sagittal x=pos -> three x=pos ; axial z=pos -> three y=pos ; coronal y=pos -> three z=-pos.
 */
export function clipPlaneThree(axis: AnatomicalAxis, positionMm: number, flip = false): PlaneThree {
  const lpsIdx = AXIS_LPS_INDEX[axis];
  const threeIdx = lpsIdx === 0 ? 0 : lpsIdx === 2 ? 1 : 2;
  const sign = lpsIdx === 1 ? -1 : 1; // coronal flips sign
  const coord = sign * positionMm; // position along the three axis
  // keep sign*(lps coord) <= pos side in LPS terms
  const keepLower = !flip;
  const normal: Vec3 = [0, 0, 0];
  // We want to keep lps_coord <= pos (keepLower). In three space lps_coord = sign * three_coord.
  // sign=+1: keep three <= coord  -> normal -e, constant = coord
  // sign=-1: lps<=pos  <=> -three<=pos <=> three >= -pos = coord -> normal +e, constant = -coord
  const dir = (keepLower ? -1 : 1) * sign;
  normal[threeIdx] = dir;
  const constant = -dir * coord;
  return { normal, constant };
}
