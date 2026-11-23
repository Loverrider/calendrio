import { describe, expect, it } from 'vitest';
import { fibres, hairPreset, hairTypes } from './hairProfile';
import { classifyHair, measureFibre } from './hairScan';

function sample(path: (t: number) => [number, number], radius: number, reverse = false) {
  const width = 400;
  const height = 320;
  const data = new Uint8ClampedArray(width * height * 4).fill(reverse ? 22 : 247);
  for (let i = 0; i <= 1600; i++) {
    const [x, y] = path(i / 1600);
    for (let py = Math.ceil(y - radius); py <= Math.floor(y + radius); py++) {
      for (let px = Math.ceil(x - radius); px <= Math.floor(x + radius); px++) {
        if (Math.hypot(px - x, py - y) > radius) continue;
        const k = (py * width + px) * 4;
        data[k] = data[k + 1] = data[k + 2] = reverse ? 218 : 33;
      }
    }
  }
  return { width, height, data };
}

const straight = (t: number): [number, number] => [48 + 304 * t, 150];

describe('analisi della ciocca', () => {
  it('distingue una ciocca dritta da onde e ricci e usa anche uno sfondo scuro', () => {
    expect(classifyHair(sample(straight, 5)).type).toBe('1A');
    const waves = sample(t => [48 + 304 * t, 150 + Math.sin(Math.PI * 4 * t) * 27], 5, true);
    expect(classifyHair(waves).type).toMatch(/^2/);
    const spiral = sample(t => {
      const a = t * Math.PI * 5.5;
      const r = 90 - 71 * t;
      return [197 + Math.cos(a) * r, 157 + Math.sin(a) * r];
    }, 4);
    expect(classifyHair(spiral).type).toMatch(/^[34]/);
  });

  it('rifiuta una foto uniforme senza campione', () => {
    expect(() => classifyHair({ width: 400, height: 320, data: new Uint8ClampedArray(400 * 320 * 4).fill(255) }))
      .toThrow('Non riesco a isolare');
  });

  it('usa la scala in millimetri e rifiuta un fusto a risoluzione insufficiente', () => {
    const image = sample(straight, 9);
    expect(measureFibre(image, 1).fibre).toBe('fine');
    expect(measureFibre(image, 1.45).fibre).toBe('media');
    expect(measureFibre(image, 2.4).fibre).toBe('spessa');
    expect(measureFibre(image, 1.17).fibre).toBeNull();
    expect(() => measureFibre(image, 0)).toThrow('millimetri');
    expect(() => measureFibre(sample(straight, 1), 5)).toThrow('meno di 5 pixel');
  });

  it('fornisce 36 combinazioni distinte di volume, caduta, onda e diametro per la geometria', () => {
    const variants = hairTypes.flatMap(({ type }) => fibres.map(({ value }) => hairPreset({ type, fibre: value })));
    const signatures = variants.map(({ volume, fall, wave, turns, fibre, spread }) =>
      [volume, fall, wave, turns, fibre, spread].join('|'));
    expect(new Set(signatures).size).toBe(36);
  });
});
