// Per-vertex confidence from photo visibility.
//   2 = seen by at least two photos, 1 = seen by one, 0 = not seen (estimated).
// A vertex is seen by a view when: it projects inside the image and the optional mask callback; its normal faces
// the camera (normal . direction to camera > minCos, default 0.2); and it is not hidden by other parts of the
// mesh. Occlusion uses a low-resolution software depth buffer rasterised from the mesh triangles per view, with a
// depth tolerance that grows with the pixel footprint (so grazing surfaces do not occlude themselves).
import {
  cameraCenter, normalize3, project, sub3, dot3,
  type Intrinsics, type Pose, type Vec3,
} from './camera';

export type ConfidenceView = {
  pose: Pose;
  intrinsics: Intrinsics;
  width: number;
  height: number;
  // true where the pixel (u, v), in the view's own pixel coordinates, belongs to the subject.
  mask?: (u: number, v: number) => boolean;
};

export type ConfidenceOptions = {
  minCos?: number;
  // Longest side of the software depth buffer in pixels.
  depthResolution?: number;
  // Extra depth tolerance in depth-buffer pixels (default 3).
  depthTolerancePx?: number;
};

export type ConfidenceResult = {
  // 0, 1 or 2 per vertex.
  confidence: Uint8Array;
  // Number of views that see each vertex (not capped).
  counts: Uint8Array;
  // visible[view][vertex]
  visible: Uint8Array[];
};

// Area-weighted vertex normals (flat xyz in, flat xyz out).
export function computeVertexNormals(positions: ArrayLike<number>, indices: ArrayLike<number>): Float32Array {
  const normals = new Float32Array(positions.length);
  for (let i = 0; i + 2 < indices.length; i += 3) {
    const a = indices[i] * 3, b = indices[i + 1] * 3, c = indices[i + 2] * 3;
    const e1x = positions[b] - positions[a], e1y = positions[b + 1] - positions[a + 1], e1z = positions[b + 2] - positions[a + 2];
    const e2x = positions[c] - positions[a], e2y = positions[c + 1] - positions[a + 1], e2z = positions[c + 2] - positions[a + 2];
    const nx = e1y * e2z - e1z * e2y, ny = e1z * e2x - e1x * e2z, nz = e1x * e2y - e1y * e2x;
    for (const o of [a, b, c]) { normals[o] += nx; normals[o + 1] += ny; normals[o + 2] += nz; }
  }
  for (let o = 0; o < normals.length; o += 3) {
    const length = Math.hypot(normals[o], normals[o + 1], normals[o + 2]);
    if (length > 0) { normals[o] /= length; normals[o + 1] /= length; normals[o + 2] /= length; }
  }
  return normals;
}

type DepthBuffer = { data: Float32Array; width: number; height: number; scale: number };

function rasteriseDepth(positions: ArrayLike<number>, indices: ArrayLike<number>, view: ConfidenceView, resolution: number): DepthBuffer {
  const scale = resolution / Math.max(view.width, view.height);
  const width = Math.max(1, Math.ceil(view.width * scale)), height = Math.max(1, Math.ceil(view.height * scale));
  const data = new Float32Array(width * height).fill(Infinity);
  const vertexCount = positions.length / 3;
  const sx = new Float32Array(vertexCount), sy = new Float32Array(vertexCount), sz = new Float32Array(vertexCount);
  for (let i = 0; i < vertexCount; i++) {
    const p = project(view.intrinsics, view.pose, [positions[i * 3], positions[i * 3 + 1], positions[i * 3 + 2]]);
    sx[i] = p[0] * scale; sy[i] = p[1] * scale; sz[i] = p[2];
  }
  for (let t = 0; t + 2 < indices.length; t += 3) {
    const i0 = indices[t], i1 = indices[t + 1], i2 = indices[t + 2];
    if (!(sz[i0] > 0 && sz[i1] > 0 && sz[i2] > 0)) continue;
    const x0 = sx[i0], y0 = sy[i0], x1 = sx[i1], y1 = sy[i1], x2 = sx[i2], y2 = sy[i2];
    const area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
    if (!Number.isFinite(area) || Math.abs(area) < 1e-12) continue;
    const minX = Math.max(0, Math.floor(Math.min(x0, x1, x2) - .5)), maxX = Math.min(width - 1, Math.ceil(Math.max(x0, x1, x2) - .5));
    const minY = Math.max(0, Math.floor(Math.min(y0, y1, y2) - .5)), maxY = Math.min(height - 1, Math.ceil(Math.max(y0, y1, y2) - .5));
    // 1/z is linear in screen space.
    const w0 = 1 / sz[i0], w1 = 1 / sz[i1], w2 = 1 / sz[i2];
    for (let y = minY; y <= maxY; y++) {
      const py = y + .5;
      for (let x = minX; x <= maxX; x++) {
        const px = x + .5;
        const l1 = ((px - x0) * (y2 - y0) - (x2 - x0) * (py - y0)) / area;
        const l2 = ((x1 - x0) * (py - y0) - (px - x0) * (y1 - y0)) / area;
        const l0 = 1 - l1 - l2;
        const eps = -1e-6;
        if (l0 < eps || l1 < eps || l2 < eps) continue;
        const z = 1 / (l0 * w0 + l1 * w1 + l2 * w2);
        if (z < data[y * width + x]) data[y * width + x] = z;
      }
    }
  }
  return { data, width, height, scale };
}

export function computeVertexConfidence(
  positions: ArrayLike<number>,
  indices: ArrayLike<number>,
  views: ConfidenceView[],
  normalsIn?: ArrayLike<number>,
  options: ConfidenceOptions = {},
): ConfidenceResult {
  const { minCos = 0.2, depthResolution = 256, depthTolerancePx = 3 } = options;
  const vertexCount = positions.length / 3;
  const normals = normalsIn ?? computeVertexNormals(positions, indices);
  const counts = new Uint8Array(vertexCount);
  const visible: Uint8Array[] = [];
  for (const view of views) {
    const flags = new Uint8Array(vertexCount);
    visible.push(flags);
    const centre = cameraCenter(view.pose);
    const depth = rasteriseDepth(positions, indices, view, depthResolution);
    for (let i = 0; i < vertexCount; i++) {
      const p: Vec3 = [positions[i * 3], positions[i * 3 + 1], positions[i * 3 + 2]];
      const toCamera = normalize3(sub3(centre, p));
      const n: Vec3 = [normals[i * 3], normals[i * 3 + 1], normals[i * 3 + 2]];
      if (dot3(n, toCamera) <= minCos) continue;
      const [u, v, z] = project(view.intrinsics, view.pose, p);
      if (!(z > 0) || !(u >= 0 && u < view.width && v >= 0 && v < view.height)) continue;
      if (view.mask && !view.mask(u, v)) continue;
      const dx = Math.min(depth.width - 1, Math.floor(u * depth.scale)), dy = Math.min(depth.height - 1, Math.floor(v * depth.scale));
      // Depth tolerance: a few buffer pixels of footprint, stretched by the surface slope (grazing angles).
      const cos = Math.max(dot3(n, toCamera), 1e-3);
      const footprint = z / (view.intrinsics.fx * depth.scale);
      const tolerance = depthTolerancePx * footprint / cos + 1e-4 * z;
      if (z <= depth.data[dy * depth.width + dx] + tolerance) { flags[i] = 1; counts[i]++; }
    }
  }
  const confidence = counts.map(c => c >= 2 ? 2 : c);
  return { confidence, counts, visible };
}
