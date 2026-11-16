import { BufferAttribute, type BufferGeometry } from 'three';
import { colormap, normalize, type ColormapName } from '../core/colormap';

export type ScalarKind = 'displacement' | 'uncertainty';

type AttrLike = { count: number; itemSize: number; getX(i: number): number; getY(i: number): number; getZ(i: number): number };

/** GLTFLoader lower-cases custom attributes (`_DISPLACEMENT` -> `_displacement`); accept both. */
export function getScalarAttribute(g: BufferGeometry, kind: ScalarKind): AttrLike | undefined {
  const lower = kind === 'displacement' ? '_displacement' : '_uncertainty';
  const attr = g.getAttribute(lower) ?? g.getAttribute(lower.toUpperCase());
  return attr as unknown as AttrLike | undefined;
}

export function scalarAt(a: AttrLike, i: number): number {
  if (a.itemSize >= 3) {
    const x = a.getX(i);
    const y = a.getY(i);
    const z = a.getZ(i);
    return Math.sqrt(x * x + y * y + z * z);
  }
  return a.getX(i);
}

/** [min,max] over all geometries that carry the attribute; null if none do. */
export function computeRange(geoms: Iterable<BufferGeometry>, kind: ScalarKind): [number, number] | null {
  let lo = Infinity;
  let hi = -Infinity;
  for (const g of geoms) {
    const a = getScalarAttribute(g, kind);
    if (!a) continue;
    for (let i = 0; i < a.count; i++) {
      const v = scalarAt(a, i);
      if (Number.isFinite(v)) {
        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
    }
  }
  return Number.isFinite(lo) ? [lo, hi] : null;
}

const CMAP: Record<ScalarKind, ColormapName> = { displacement: 'viridis', uncertainty: 'magma' };
export const colormapFor = (k: ScalarKind): ColormapName => CMAP[k];

/** Writes (or reuses) a per-vertex `color` attribute. Returns false if the attribute is missing. */
export function applyScalarColors(g: BufferGeometry, kind: ScalarKind, range: [number, number]): boolean {
  const a = getScalarAttribute(g, kind);
  if (!a) return false;
  const key = `${kind}:${range[0]}:${range[1]}`;
  if (g.userData.colorKey === key && g.getAttribute('color')) return true;
  let colors = g.getAttribute('color') as BufferAttribute | undefined;
  if (!colors || colors.count !== a.count || colors.itemSize !== 3) {
    colors = new BufferAttribute(new Float32Array(a.count * 3), 3);
    g.setAttribute('color', colors);
  }
  const arr = colors.array as Float32Array;
  for (let i = 0; i < a.count; i++) {
    const [r, gg, b] = colormap(CMAP[kind], normalize(scalarAt(a, i), range[0], range[1]));
    arr[i * 3] = r;
    arr[i * 3 + 1] = gg;
    arr[i * 3 + 2] = b;
  }
  colors.needsUpdate = true;
  g.userData.colorKey = key;
  return true;
}
