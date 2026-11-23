import { describe, expect, it } from 'vitest';
import { allocateGroom, fillGroom, priorHairline, scalpGrid, strandPoints, strandsPerRow, type GroomSurface } from './groom';
import { demoHair, hairTypes } from './hairProfile';

const surface: GroomSurface = {
  scalp: { x: 0, y: .54, z: -.12, rx: .52, ry: .78, rz: .60 },
  radii: new Float32Array((scalpGrid.across + 1) * (scalpGrid.down + 1)).fill(1),
  guideRadii: new Float32Array((scalpGrid.across + 1) * (scalpGrid.down + 1)).fill(1),
  hairline: Float32Array.from({ length: scalpGrid.across + 1 }, (_, i) =>
    priorHairline((2 * i / scalpGrid.across - 1) * scalpGrid.u)),
};

describe('Middle Part fibres', () => {
  it('keeps the preview aligned with a blockwise final groom past a texture row boundary', () => {
    const preview = allocateGroom(strandsPerRow + 11);
    const final = allocateGroom(3 * strandsPerRow);
    fillGroom(surface, demoHair, preview, 0, preview.count);
    fillGroom(surface, demoHair, final, 0, strandsPerRow - 1);
    fillGroom(surface, demoHair, final, strandsPerRow - 1, final.count);
    expect(final.height).toBe(3);
    expect(final.knots.slice(0, preview.count * strandPoints * 4))
      .toEqual(preview.knots.slice(0, preview.count * strandPoints * 4));
  });

  it('anchors roots, preserves the cut at front and rear, and tapers individual strands', () => {
    const groom = allocateGroom(1024);
    fillGroom(surface, demoHair, groom, 0, groom.count);
    const { x, y, z, rx, ry, rz } = surface.scalp;
    let behind = 0;
    let middleNape = 0;
    for (let i = 0; i < groom.count; i++) {
      const start = i * strandPoints * 4;
      const [px, py, pz, radius] = groom.knots.subarray(start, start + 4);
      expect(Math.hypot((px - x) / rx, (py - y) / ry, (pz - z) / rz)).toBeCloseTo(1, 2);
      expect(radius).toBeGreaterThan(.00009);
      expect(groom.knots[start + strandPoints * 4 - 1]).toBeCloseTo(radius * .20, 8);
      if (pz < z - .35) behind++;
      if (pz < z - .47 && Math.abs(px) < .04) middleNape++;
    }
    expect(behind / groom.count).toBeGreaterThan(.20);
    expect(middleNape / behind).toBeGreaterThan(.03);
  });

  it('generates finite independent curves for every supported texture and shaft width', () => {
    const fine = allocateGroom(128);
    const thick = allocateGroom(128);
    for (const { type } of hairTypes) {
      fillGroom(surface, { type, fibre: 'fine' }, fine, 0, fine.count);
      fillGroom(surface, { type, fibre: 'spessa' }, thick, 0, thick.count);
      expect(fine.knots.every(Number.isFinite) && thick.knots.every(Number.isFinite)).toBe(true);
      expect(fine.knots[3]).toBeLessThan(thick.knots[3]);
      expect(fine.knots[0]).not.toEqual(fine.knots[strandPoints * 4]);
    }
  });

  it('keeps short and long fibres outside the measured shell after their roots emerge', () => {
    const measuredRadius = 1.071;
    const raised = { ...surface, radii: surface.radii.map(() => measuredRadius) };
    const groom = allocateGroom(384);
    fillGroom(raised, demoHair, groom, 0, groom.count);
    const { x, y, z, rx, ry, rz } = surface.scalp;
    let closest = Infinity;
    for (let fibre = 0; fibre < groom.count; fibre++) {
      for (let knot = 4; knot < strandPoints; knot++) {
        const i = (fibre * strandPoints + knot) * 4;
        const px = (groom.knots[i] - x) / rx;
        const py = (groom.knots[i + 1] - y) / ry;
        const pz = (groom.knots[i + 2] - z) / rz;
        closest = Math.min(closest, Math.hypot(px, py, pz));
      }
    }
    expect(closest).toBeGreaterThanOrEqual(measuredRadius);
  });
});
