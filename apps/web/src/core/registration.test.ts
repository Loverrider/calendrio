import { describe, expect, it } from 'vitest';
import { parseRegistrationPoints } from './registration';

describe('registration landmark input', () => {
  it('permits optional initial landmarks to be empty', () => {
    expect(parseRegistrationPoints('', false)).toEqual({});
  });
  it('requires paired three-dimensional landmarks for landmark fitting', () => {
    expect(() => parseRegistrationPoints('', true)).toThrow();
    expect(() => parseRegistrationPoints('{"fixed":[[0,0,0]]}', true)).toThrow();
    expect(() => parseRegistrationPoints('{"fixed":[[0,0],[1,0],[0,1]],"moving":[[0,0],[1,0],[0,1]]}', true)).toThrow();
  });
  it('keeps fitting and validation points separate', () => {
    const fit = [[0,0,0], [1,0,0], [0,1,0]], check = [[0,0,2]];
    expect(parseRegistrationPoints(JSON.stringify({fixed: fit, moving: fit,
      validation_fixed: check, validation_moving: check}), true)).toEqual({
      fixed_landmarks_mm: fit, moving_landmarks_mm: fit,
      validation_fixed_mm: check, validation_moving_mm: check,
    });
  });
  it('rejects unequal counts, null coordinates and unknown keys', () => {
    const fit = [[0,0,0], [1,0,0], [0,1,0]];
    expect(() => parseRegistrationPoints(JSON.stringify({fixed: fit, moving: fit.slice(1)}), true)).toThrow();
    expect(() => parseRegistrationPoints(JSON.stringify({fixed: [[null,0,0], ...fit], moving: [[0,0,0], ...fit]}), true)).toThrow();
    expect(() => parseRegistrationPoints('{"RAS":[]}', false)).toThrow();
  });
});
