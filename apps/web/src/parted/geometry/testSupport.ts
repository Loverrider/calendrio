// Shared helpers for the geometry tests (not imported by the app).
import canonicalObj from '../../../public/parted/canonical-face.obj?raw';
import type { Vec2, Vec3 } from './camera';

// Deterministic pseudo-random numbers (mulberry32) and Gaussian noise.
export function rng(seed: number) {
  let a = seed >>> 0;
  const uniform = () => {
    a = a + 0x6d2b79f5 >>> 0;
    let t = Math.imul(a ^ a >>> 15, 1 | a);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
  const gauss = () => Math.sqrt(-2 * Math.log(1 - uniform())) * Math.cos(2 * Math.PI * uniform());
  return { uniform, gauss };
}

// MediaPipe canonical face model: 468 vertices in centimetres, +Y up, the face looks towards +Z,
// +X towards the viewer's right (the subject's left): same axes as the Parted scene.
export function canonicalFace(): { vertices: Vec3[]; indices: number[] } {
  const vertices: Vec3[] = [];
  const indices: number[] = [];
  for (const line of canonicalObj.split(/\r?\n/)) {
    if (line.startsWith('v ')) {
      const [x, y, z] = line.trim().split(/\s+/).slice(1).map(Number);
      vertices.push([x, y, z]);
    }
    if (line.startsWith('f ')) indices.push(...line.trim().split(/\s+/).slice(1).map(value => Number.parseInt(value, 10) - 1));
  }
  return { vertices, indices };
}

export const faceWidth = (vertices: readonly Vec3[]) => Math.abs(vertices[454][0] - vertices[234][0]);

// Area-weighted vertex normals of an indexed triangle mesh.
export function meshNormals(vertices: readonly Vec3[], indices: ArrayLike<number>): Vec3[] {
  const normals: Vec3[] = vertices.map(() => [0, 0, 0]);
  for (let i = 0; i + 2 < indices.length; i += 3) {
    const a = vertices[indices[i]], b = vertices[indices[i + 1]], c = vertices[indices[i + 2]];
    const e1: Vec3 = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], e2: Vec3 = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
    const n: Vec3 = [e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0]];
    for (const index of [indices[i], indices[i + 1], indices[i + 2]]) for (let k = 0; k < 3; k++) normals[index][k] += n[k];
  }
  return normals.map(n => {
    const length = Math.hypot(n[0], n[1], n[2]) || 1;
    return [n[0] / length, n[1] / length, n[2] / length];
  });
}

// Andrew's monotone chain, counter-clockwise.
export function convexHull(points: readonly Vec2[]): Vec2[] {
  const sorted = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (sorted.length < 3) return sorted;
  const cross = (o: Vec2, a: Vec2, b: Vec2) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower: Vec2[] = [];
  for (const p of sorted) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  const upper: Vec2[] = [];
  for (const p of [...sorted].reverse()) {
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
    upper.push(p);
  }
  return [...lower.slice(0, -1), ...upper.slice(0, -1)];
}

// Fills a convex polygon (pixel centres at +0.5) into a mask with value 1.
export function fillConvex(mask: Uint8Array, width: number, height: number, polygon: readonly Vec2[]) {
  for (let y = 0; y < height; y++) {
    const py = y + .5;
    let left = Infinity, right = -Infinity;
    for (let i = 0; i < polygon.length; i++) {
      const a = polygon[i], b = polygon[(i + 1) % polygon.length];
      if ((a[1] <= py && b[1] > py) || (b[1] <= py && a[1] > py)) {
        const x = a[0] + (py - a[1]) / (b[1] - a[1]) * (b[0] - a[0]);
        left = Math.min(left, x);
        right = Math.max(right, x);
      }
    }
    if (left > right) continue;
    for (let x = Math.max(0, Math.ceil(left - .5)); x <= Math.min(width - 1, Math.floor(right - .5)); x++) mask[y * width + x] = 1;
  }
}
