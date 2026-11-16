import { describe, expect, it } from 'vitest';
import { Vector3 } from 'three';
import { clipPlaneThree, lpsToThree, lpsToThreeMatrix, threeToLps } from './lps';

const apply = (p: [number, number, number]) => new Vector3(...p).applyMatrix4(lpsToThreeMatrix()).toArray();

describe('LPS -> three matrix', () => {
  it('maps anterior (LPS -y) to three +z (toward the default camera)', () => {
    expect(apply([0, -1, 0])).toEqual([0, 0, 1]);
  });
  it('maps superior (LPS +z) to three +y (up on screen)', () => {
    expect(apply([0, 0, 1])).toEqual([0, 1, 0]);
  });
  it('maps left (LPS +x) to three +x', () => {
    expect(apply([1, 0, 0])).toEqual([1, 0, 0]);
  });
  it('is a proper rotation (determinant +1) and orthonormal', () => {
    const m = lpsToThreeMatrix();
    expect(m.determinant()).toBeCloseTo(1, 12);
    const t = m.clone().transpose();
    const prod = m.clone().multiply(t);
    expect(prod.elements.every((v, i) => Math.abs(v - (i % 5 === 0 ? 1 : 0)) < 1e-12)).toBe(true);
  });
  it('lpsToThree / threeToLps agree with the matrix and invert each other', () => {
    const p: [number, number, number] = [12.5, -30, 7];
    expect(lpsToThree(p)).toEqual(apply(p));
    expect(threeToLps(lpsToThree(p))).toEqual(p);
  });
  it('does not rescale (mm stay mm)', () => {
    expect(apply([10, 20, 30])).toEqual([10, 30, -20]);
  });
});

describe('clipPlaneThree', () => {
  const keeps = (axis: 'sagittal' | 'coronal' | 'axial', pos: number, flip: boolean, lps: [number, number, number]) => {
    const pl = clipPlaneThree(axis, pos, flip);
    const t = lpsToThree(lps);
    return pl.normal[0] * t[0] + pl.normal[1] * t[1] + pl.normal[2] * t[2] + pl.constant >= 0;
  };
  it('sagittal keeps smaller LPS x by default', () => {
    expect(keeps('sagittal', 5, false, [0, 0, 0])).toBe(true);
    expect(keeps('sagittal', 5, false, [10, 0, 0])).toBe(false);
    expect(keeps('sagittal', 5, true, [10, 0, 0])).toBe(true);
  });
  it('axial keeps lower z; coronal keeps smaller LPS y (more anterior)', () => {
    expect(keeps('axial', 20, false, [0, 0, 10])).toBe(true);
    expect(keeps('axial', 20, false, [0, 0, 30])).toBe(false);
    expect(keeps('coronal', -10, false, [0, -50, 0])).toBe(true);
    expect(keeps('coronal', -10, false, [0, 30, 0])).toBe(false);
  });
});
