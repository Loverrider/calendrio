import type { AnatomicalClass, Layer } from '../api/types';

export const CLASS_LABEL: Record<AnatomicalClass, string> = {
  SKELETAL: 'Skeletal',
  CARTILAGINOUS: 'Cartilaginous',
  MUSCULAR: 'Muscular',
  SOFT_TISSUE: 'Soft tissue',
  OTHER: 'Other',
};

export const CLASS_ORDER: AnatomicalClass[] = ['SKELETAL', 'CARTILAGINOUS', 'MUSCULAR', 'SOFT_TISSUE', 'OTHER'];

/** Default display colours per anatomical class (Anatomical view mode). */
export const CLASS_COLOR: Record<AnatomicalClass, string> = {
  SKELETAL: '#e6dfc8',
  CARTILAGINOUS: '#7fc8d8',
  MUSCULAR: '#c2504a',
  SOFT_TISSUE: '#e3b79f',
  OTHER: '#98a3b3',
};

function hashString(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function shade(hex: string, delta: number): string {
  const n = parseInt(hex.slice(1), 16);
  const c = (v: number) => Math.max(0, Math.min(255, Math.round(v + delta)));
  const r = c((n >> 16) & 255);
  const g = c((n >> 8) & 255);
  const b = c(n & 255);
  return `#${((1 << 24) | (r << 16) | (g << 8) | b).toString(16).slice(1)}`;
}

/** Class colour with a small deterministic per-layer lightness offset so siblings stay distinguishable. */
export function layerColor(layer: Pick<Layer, 'id' | 'anatomical_class'>): string {
  const base = CLASS_COLOR[layer.anatomical_class] ?? CLASS_COLOR.OTHER;
  const off = (hashString(layer.id) % 41) - 20; // -20..+20
  return shade(base, off);
}
