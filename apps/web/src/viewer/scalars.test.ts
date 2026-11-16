import { describe, expect, it } from 'vitest';
import { BufferAttribute, BufferGeometry } from 'three';
import { applyScalarColors, computeRange, getScalarAttribute } from './scalars';
import { viridis } from '../core/colormap';

function geom(disp: number[][], unc?: number[]): BufferGeometry {
  const g = new BufferGeometry();
  g.setAttribute('position', new BufferAttribute(new Float32Array(disp.length * 3), 3));
  g.setAttribute('_displacement', new BufferAttribute(new Float32Array(disp.flat()), 3));
  if (unc) g.setAttribute('_uncertainty', new BufferAttribute(new Float32Array(unc), 1));
  return g;
}

describe('scalar attributes', () => {
  it('computes |displacement| range across geometries and returns null when absent', () => {
    const a = geom([[3, 4, 0], [0, 0, 0]]);
    const b = geom([[0, 0, 12]]);
    expect(computeRange([a, b], 'displacement')).toEqual([0, 12]);
    expect(computeRange([a], 'uncertainty')).toBeNull();
    expect(computeRange([geom([[0, 0, 1]], [0.2, 0.8])], 'uncertainty')?.map((v) => +v.toFixed(2))).toEqual([0.2, 0.8]);
  });

  it('writes viridis vertex colours: low -> purple, high -> yellow', () => {
    const g = geom([[0, 0, 0], [0, 0, 10]]);
    expect(applyScalarColors(g, 'displacement', [0, 10])).toBe(true);
    const c = g.getAttribute('color').array as Float32Array;
    expect(Array.from(c.slice(0, 3))).toEqual(viridis(0).map((v) => Math.fround(v)));
    expect(Array.from(c.slice(3, 6))).toEqual(viridis(1).map((v) => Math.fround(v)));
    expect(getScalarAttribute(g, 'uncertainty')).toBeUndefined();
    expect(applyScalarColors(g, 'uncertainty', [0, 1])).toBe(false);
  });
});
