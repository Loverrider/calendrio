import { describe, expect, it } from 'vitest';
import { cameraCenter, intrinsicsFromFocal35, poseFromYawPitch, sub3, normalize3, dot3, type Vec3 } from './camera';
import { computeVertexConfidence, computeVertexNormals, type ConfidenceView } from './confidence';

// UV sphere: positions (flat), indices, analytic normals.
function sphere(radius: number, centre: Vec3, rings: number, segments: number) {
  const positions: number[] = [], normals: number[] = [], indices: number[] = [];
  for (let r = 0; r <= rings; r++) {
    const phi = Math.PI * r / rings;
    for (let s = 0; s <= segments; s++) {
      const theta = 2 * Math.PI * s / segments;
      const n: Vec3 = [Math.sin(phi) * Math.cos(theta), Math.cos(phi), Math.sin(phi) * Math.sin(theta)];
      normals.push(...n);
      positions.push(centre[0] + radius * n[0], centre[1] + radius * n[1], centre[2] + radius * n[2]);
    }
  }
  for (let r = 0; r < rings; r++) for (let s = 0; s < segments; s++) {
    const a = r * (segments + 1) + s, b = a + segments + 1;
    indices.push(a, a + 1, b, a + 1, b + 1, b);
  }
  return { positions, normals, indices };
}

const size = 512;
const intr = intrinsicsFromFocal35(50, size, size);
const view = (yaw: number, distance = 5, extra: Partial<ConfidenceView> = {}): ConfidenceView =>
  ({ pose: poseFromYawPitch(yaw, 0, distance), intrinsics: intr, width: size, height: size, ...extra });
const point = (positions: ArrayLike<number>, i: number): Vec3 => [positions[i * 3], positions[i * 3 + 1], positions[i * 3 + 2]];

describe('computeVertexConfidence', () => {
  it('counts the views seeing each vertex of a sphere seen from front, right and left', () => {
    const { positions, normals, indices } = sphere(1, [0, 0, 0], 60, 60);
    const views = [view(0), view(90), view(-90)];
    const result = computeVertexConfidence(positions, indices, views, normals);
    // Convex object: visible iff normal . toCamera > 0.2 (perspective direction), no occlusion.
    let mismatches = 0;
    const vertexCount = positions.length / 3;
    for (let i = 0; i < vertexCount; i++) {
      const p = point(positions, i), n = point(normals, i);
      let expected = 0;
      views.forEach((v, k) => {
        const seen = dot3(n, normalize3(sub3(cameraCenter(v.pose), p))) > 0.2 ? 1 : 0;
        expected += seen;
        if (result.visible[k][i] !== seen) mismatches++;
      });
      if (result.counts[i] !== expected) mismatches++;
    }
    expect(mismatches / (vertexCount * 4)).toBeLessThan(0.002);
    // Landmark cases.
    const nearest = (target: Vec3) => {
      let best = 0, d = Infinity;
      for (let i = 0; i < vertexCount; i++) {
        const q = point(positions, i);
        const dist = Math.hypot(q[0] - target[0], q[1] - target[1], q[2] - target[2]);
        if (dist < d) { d = dist; best = i; }
      }
      return best;
    };
    const front = nearest([0, 0, 1]), frontRight = nearest([-Math.SQRT1_2, 0, Math.SQRT1_2]);
    const back = nearest([0, 0, -1]), top = nearest([0, 1, 0]);
    expect(result.confidence[front]).toBe(1);
    expect(result.counts[front]).toBe(1);
    expect(result.confidence[frontRight]).toBe(2); // right is camera at -x: seen by front and right
    expect(result.confidence[back]).toBe(0);
    expect(result.confidence[top]).toBe(0); // grazing for all three
  });

  it('hides vertices behind an occluder and honours the mask callback', () => {
    const target = sphere(1, [0, 0, 0], 50, 50);
    const occluder = sphere(.5, [0, 0, 2.5], 30, 30);
    const positions = [...target.positions, ...occluder.positions];
    const indices = [...target.indices, ...occluder.indices.map(i => i + target.positions.length / 3)];
    const normals = [...target.normals, ...occluder.normals];
    const front = view(0);
    const result = computeVertexConfidence(positions, indices, [front], normals);
    const centre = cameraCenter(front.pose);
    let mismatches = 0, hiddenByOccluder = 0;
    for (let i = 0; i < target.positions.length / 3; i++) {
      const p = point(positions, i), n = point(normals, i);
      const direction = normalize3(sub3(p, centre));
      // ray (camera -> vertex) vs the occluder sphere
      const oc = sub3(centre, [0, 0, 2.5]);
      const b = dot3(oc, direction), c = dot3(oc, oc) - .25;
      const disc = b * b - c;
      const hit = disc > 0 && -b - Math.sqrt(disc) > 0 && -b - Math.sqrt(disc) < Math.hypot(...sub3(p, centre));
      const facing = dot3(n, normalize3(sub3(centre, p))) > 0.2;
      if (facing && hit) hiddenByOccluder++;
      // Skip the thin band where the occluder silhouette passes within ~1 depth pixel of the vertex.
      const margin = Math.abs(disc) < 0.03 * .25;
      if (!margin && result.counts[i] !== (facing && !hit ? 1 : 0)) mismatches++;
    }
    expect(hiddenByOccluder).toBeGreaterThan(50);
    expect(mismatches).toBeLessThanOrEqual(2);

    const masked = computeVertexConfidence(target.positions, target.indices, [view(0, 5, { mask: u => u < size / 2 })], target.normals);
    const vertexCount = target.positions.length / 3;
    let seenRight = 0, seenLeft = 0;
    for (let i = 0; i < vertexCount; i++) if (masked.counts[i]) {
      if (target.positions[i * 3] > 0) seenRight++; else seenLeft++;
    }
    expect(seenRight).toBe(0); // camera at +z looking at -z: +x is on the right half of the image
    expect(seenLeft).toBeGreaterThan(100);
  });

  it('computes area-weighted normals that match the analytic ones', () => {
    const { positions, normals, indices } = sphere(2, [1, 0, 0], 30, 30);
    const computed = computeVertexNormals(positions, indices);
    let worst = 1;
    for (let i = 0; i < positions.length / 3; i++) {
      // skip the poles where triangles degenerate
      if (Math.abs(normals[i * 3 + 1]) > 0.99) continue;
      worst = Math.min(worst, dot3(point(normals, i), point(computed, i)));
    }
    expect(worst).toBeGreaterThan(0.99); // 30x30 faceting: a few degrees of difference
  });

  it('is fast enough for ~10k vertices and 3 views', () => {
    const { positions, normals, indices } = sphere(1, [0, 0, 0], 100, 100); // 10 201 vertices, 20 000 triangles
    const views = [view(0), view(90), view(-90)];
    computeVertexConfidence(positions, indices, views, normals); // warm-up
    const start = performance.now();
    const runs = 5;
    for (let k = 0; k < runs; k++) computeVertexConfidence(positions, indices, views, normals);
    const milliseconds = (performance.now() - start) / runs;
    console.log(`confidence: ${positions.length / 3} vertices, ${indices.length / 3} triangles, 3 views: ${milliseconds.toFixed(1)} ms`);
    expect(milliseconds).toBeLessThan(250);
  });
});
