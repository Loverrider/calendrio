import * as THREE from 'three';
import type { buildHead } from './head';
import { priorHairline, scalpAxis, scalpGrid, type GroomSurface } from './groom';

export function groomSurface(head: ReturnType<typeof buildHead>): GroomSurface {
  const { scalp, skull, frontView } = head;
  const { across, down, u: uMax, v: vMax } = scalpGrid;
  const radii = new Float32Array((across + 1) * (down + 1));
  const measured = new Float32Array(across + 1).fill(NaN);
  const hairline = new Float32Array(across + 1);
  const center = new THREE.Vector3(scalp.x, scalp.y, scalp.z);
  const ray = new THREE.Raycaster();
  const direction = new THREE.Vector3();
  const material = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide });
  const shell = new THREE.Mesh(skull.geometry, material);
  const hits: THREE.Intersection[] = [];
  const { scan, projectX, projectY } = frontView;
  const sample = new THREE.Vector3();
  try {
    for (let column = 0; column <= across; column++) {
      const u = (2 * column / across - 1) * uMax;
      let sawHair = false;
      for (let row = 0; row <= down; row++) {
        const v = (2 * row / down - 1) * vMax;
        const [x, y, z] = scalpAxis(u, v);
        direction.set(x * scalp.rx, y * scalp.ry, z * scalp.rz);
        const step = direction.length();
        ray.ray.origin.copy(center);
        ray.ray.direction.copy(direction).divideScalar(step);
        hits.length = 0;
        shell.raycast(ray, hits);
        const radius = hits.reduce((furthest, hit) => Math.max(furthest, hit.distance / step), 0);
        radii[row * (across + 1) + column] = radius || 1;
        if (Math.abs(u) > .90 || v < .47 || v > 1.26 || Number.isFinite(measured[column])) continue;
        sample.copy(center).addScaledVector(direction, radius || 1);
        let ix: number, iy: number;
        if (frontView.project) {
          // v2: the perspective camera of the front photo.
          const [u, v] = frontView.project(sample);
          ix = Math.floor(u * scan.width);
          iy = Math.floor(v * scan.height);
        } else {
          sample.setZ(1);
          ix = Math.floor(projectX.dot(sample) * scan.width);
          iy = Math.floor((1 - projectY.dot(sample)) * scan.height);
        }
        if (ix < 0 || ix >= scan.width || iy < 0 || iy >= scan.height) continue;
        const label = scan.mask[iy * scan.width + ix];
        if (label === 1) sawHair = true;
        if (sawHair && label === 3) measured[column] = v;
      }
    }
  } finally {
    material.dispose();
  }
  for (let column = 0; column <= across; column++) {
    const u = (2 * column / across - 1) * uMax;
    const prior = priorHairline(u);
    const nearby = Array.from(measured.subarray(Math.max(0, column - 3), column + 4)).filter(Number.isFinite);
    const local = nearby.reduce((sum, value) => sum + value, 0) / Math.max(1, nearby.length);
    const adjustment = THREE.MathUtils.clamp(local - prior, -.13, .09);
    hairline[column] = prior + adjustment * Math.min(1, nearby.length / 5) * .66;
  }
  return { scalp, radii, guideRadii: smoothScalp(radii), hairline };
}

function smoothScalp(radii: Float32Array) {
  const width = scalpGrid.across + 1;
  const height = scalpGrid.down + 1;
  let current = radii;
  for (let pass = 0; pass < 3; pass++) {
    const next = new Float32Array(radii.length);
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const i = y * width + x;
        const horizontal = current[y * width + Math.max(0, x - 1)] + current[y * width + Math.min(width - 1, x + 1)];
        const vertical = current[Math.max(0, y - 1) * width + x] + current[Math.min(height - 1, y + 1) * width + x];
        next[i] = .38 * current[i] + .155 * (horizontal + vertical);
      }
    }
    current = next;
  }
  return current;
}
