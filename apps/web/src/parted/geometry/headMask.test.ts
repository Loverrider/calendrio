import { describe, expect, it } from 'vitest';
import { keepHeadComponent } from './headMask';

function paintRect(mask: Uint8Array, width: number, x0: number, y0: number, x1: number, y1: number, label: number) {
  for (let y = y0; y <= y1; y++) {
    for (let x = x0; x <= x1; x++) mask[y * width + x] = label;
  }
}

describe('keepHeadComponent', () => {
  it('removes disconnected hallucinated blobs and keeps the component with the most hair', () => {
    const w = 40, h = 40;
    const source = new Uint8Array(w * h);
    // Larger skin-only hallucinated blob (12x12 = 144 px, 0 hair)
    paintRect(source, w, 2, 2, 13, 13, 2);
    // Smaller head blob with hair (10x10 = 100 px, 40 hair)
    paintRect(source, w, 20, 20, 29, 29, 3);
    paintRect(source, w, 20, 20, 29, 23, 1);

    const res = keepHeadComponent(source, w, h);
    expect(res.components).toBe(2);
    expect(res.kept).toBe(100);
    expect(res.removed).toBe(144);
    expect(res.mask[5 * w + 5]).toBe(0);
    expect(res.mask[21 * w + 25]).toBe(1);
    expect(res.mask[26 * w + 25]).toBe(3);
  });

  it('falls back to the largest foreground area when no component has hair', () => {
    const w = 30, h = 30;
    const source = new Uint8Array(w * h);
    paintRect(source, w, 1, 1, 4, 4, 3); // 16 px
    paintRect(source, w, 10, 10, 19, 19, 2); // 100 px

    const res = keepHeadComponent(source, w, h);
    expect(res.components).toBe(2);
    expect(res.kept).toBe(100);
    expect(res.removed).toBe(16);
    expect(res.mask[2 * w + 2]).toBe(0);
    expect(res.mask[15 * w + 15]).toBe(2);
  });

  it('returns the source mask unchanged for single-component or empty masks', () => {
    const empty = new Uint8Array(25);
    const resEmpty = keepHeadComponent(empty, 5, 5);
    expect(resEmpty).toEqual({ mask: empty, kept: 0, removed: 0, components: 0 });

    const single = new Uint8Array(100);
    paintRect(single, 10, 2, 2, 6, 6, 3);
    const resSingle = keepHeadComponent(single, 10, 10);
    expect(resSingle.components).toBe(1);
    expect(resSingle.kept).toBe(25);
    expect(resSingle.removed).toBe(0);
    expect(resSingle.mask).toBe(single);
  });
});
