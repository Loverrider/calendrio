// Similarity transform x' = s R x + t between two point sets with known correspondences (Umeyama / Horn closed form),
// and its action on a camera pose. Used to place the multi-view fit into the scene frame of the existing pipeline.
import { add3, mulVec3, matrixFromQuaternion, scale3, sub3, transpose3, mul3, type Mat3, type Pose, type Vec3 } from './camera';

export type Similarity = { scale: number; R: Mat3; t: Vec3 };

// Eigenvector of the largest eigenvalue of a symmetric 4x4 matrix (cyclic Jacobi).
function dominantEigenvector(matrix: number[][]): number[] {
  const a = matrix.map(row => [...row]);
  const v = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]];
  for (let sweep = 0; sweep < 60; sweep++) {
    let off = 0;
    for (let p = 0; p < 4; p++) for (let q = p + 1; q < 4; q++) off += a[p][q] * a[p][q];
    if (off < 1e-30) break;
    for (let p = 0; p < 4; p++) {
      for (let q = p + 1; q < 4; q++) {
        if (Math.abs(a[p][q]) < 1e-300) continue;
        const theta = (a[q][q] - a[p][p]) / (2 * a[p][q]);
        const t = Math.sign(theta || 1) / (Math.abs(theta) + Math.sqrt(theta * theta + 1));
        const c = 1 / Math.sqrt(t * t + 1), s = t * c;
        for (let k = 0; k < 4; k++) {
          const akp = a[k][p], akq = a[k][q];
          a[k][p] = c * akp - s * akq; a[k][q] = s * akp + c * akq;
        }
        for (let k = 0; k < 4; k++) {
          const apk = a[p][k], aqk = a[q][k];
          a[p][k] = c * apk - s * aqk; a[q][k] = s * apk + c * aqk;
        }
        for (let k = 0; k < 4; k++) {
          const vkp = v[k][p], vkq = v[k][q];
          v[k][p] = c * vkp - s * vkq; v[k][q] = s * vkp + c * vkq;
        }
      }
    }
  }
  let best = 0;
  for (let i = 1; i < 4; i++) if (a[i][i] > a[best][best]) best = i;
  return [v[0][best], v[1][best], v[2][best], v[3][best]];
}

// dst ~ scale * R * src + t, least squares.
export function umeyama(src: ArrayLike<Vec3>, dst: ArrayLike<Vec3>): Similarity {
  const n = Math.min(src.length, dst.length);
  const meanSrc: Vec3 = [0, 0, 0], meanDst: Vec3 = [0, 0, 0];
  for (let i = 0; i < n; i++) for (let k = 0; k < 3; k++) { meanSrc[k] += src[i][k] / n; meanDst[k] += dst[i][k] / n; }
  const S = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
  let varianceSrc = 0;
  for (let i = 0; i < n; i++) {
    const a = sub3(src[i], meanSrc), b = sub3(dst[i], meanDst);
    for (let r = 0; r < 3; r++) for (let c = 0; c < 3; c++) S[r][c] += a[r] * b[c];
    varianceSrc += a[0] * a[0] + a[1] * a[1] + a[2] * a[2];
  }
  const [sxx, sxy, sxz] = S[0], [syx, syy, syz] = S[1], [szx, szy, szz] = S[2];
  const q = dominantEigenvector([
    [sxx + syy + szz, syz - szy, szx - sxz, sxy - syx],
    [syz - szy, sxx - syy - szz, sxy + syx, szx + sxz],
    [szx - sxz, sxy + syx, -sxx + syy - szz, syz + szy],
    [sxy - syx, szx + sxz, syz + szy, -sxx - syy + szz],
  ]);
  const R = matrixFromQuaternion([q[1], q[2], q[3], q[0]]);
  let numerator = 0;
  for (let i = 0; i < n; i++) {
    const rotated = mulVec3(R, sub3(src[i], meanSrc)), b = sub3(dst[i], meanDst);
    numerator += rotated[0] * b[0] + rotated[1] * b[1] + rotated[2] * b[2];
  }
  const scale = varianceSrc > 0 ? numerator / varianceSrc : 1;
  return { scale, R, t: sub3(meanDst, scale3(mulVec3(R, meanSrc), scale)) };
}

export const applySimilarity = (similarity: Similarity, p: Vec3): Vec3 =>
  add3(scale3(mulVec3(similarity.R, p), similarity.scale), similarity.t);

// Pose of a camera (scene -> camera, in the source units) expressed in the destination frame and units.
// p_cam' = s p_cam = R_c R^T (x' - t) + s t_c, with x' = s R x + t.
export function applySimilarityToPose(similarity: Similarity, pose: Pose): Pose {
  const R = mul3(pose.R, transpose3(similarity.R));
  return { R, t: sub3(scale3(pose.t, similarity.scale), mulVec3(R, similarity.t)) };
}
