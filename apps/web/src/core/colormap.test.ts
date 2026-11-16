import { describe, expect, it } from 'vitest';
import { colormap, gradientCss, magma, normalize, viridis } from './colormap';

const lum = ([r, g, b]: [number, number, number]) => 0.2126 * r + 0.7152 * g + 0.0722 * b;

describe('colormap', () => {
  it('viridis endpoints are the canonical dark purple and yellow', () => {
    expect(viridis(0).map((v) => Math.round(v * 255))).toEqual([0x44, 0x01, 0x54]);
    expect(viridis(1).map((v) => Math.round(v * 255))).toEqual([0xfd, 0xe7, 0x25]);
  });
  it('clamps out-of-range and non-finite input', () => {
    expect(viridis(-5)).toEqual(viridis(0));
    expect(viridis(7)).toEqual(viridis(1));
    expect(viridis(NaN)).toEqual(viridis(0));
  });
  it('interpolates continuously and keeps channels within [0,1]', () => {
    for (let i = 0; i <= 100; i++) {
      const c = viridis(i / 100);
      expect(c.every((v) => v >= 0 && v <= 1)).toBe(true);
    }
    const a = viridis(0.5);
    const b = viridis(0.501);
    expect(Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]) + Math.abs(a[2] - b[2])).toBeLessThan(0.02);
  });
  it('luminance increases monotonically (perceptual ordering)', () => {
    let prev = -1;
    for (let i = 0; i <= 50; i++) {
      const l = lum(viridis(i / 50));
      expect(l).toBeGreaterThanOrEqual(prev - 1e-9);
      prev = l;
    }
    prev = -1;
    for (let i = 0; i <= 50; i++) {
      const l = lum(magma(i / 50));
      expect(l).toBeGreaterThanOrEqual(prev - 1e-9);
      prev = l;
    }
  });
  it('normalize handles degenerate ranges', () => {
    expect(normalize(5, 0, 10)).toBe(0.5);
    expect(normalize(5, 3, 3)).toBe(0);
    expect(normalize(-1, 0, 10)).toBe(0);
    expect(normalize(99, 0, 10)).toBe(1);
  });
  it('colormap() dispatches by name; gradientCss builds a gradient', () => {
    expect(colormap('magma', 0.3)).toEqual(magma(0.3));
    expect(gradientCss('viridis')).toMatch(/^linear-gradient\(to top, rgb\(68, 1, 84\) 0\.0%/);
  });
});
