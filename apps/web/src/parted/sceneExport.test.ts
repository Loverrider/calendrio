import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import {
  buildSceneJson, dilateTexels, encodeGroom, groomCurves, photoCameraJson, sceneCamera, sphericalUv, stageLightSpecs, unwrapSpherical,
  type GroomCurves,
} from './sceneExport';
import { intrinsicsFromFocal35, poseFromYawPitch } from './geometry/camera';
import { allocateGroom, strandPoints } from './groom';
import { cameraFovDeg, cameraTarget } from './benchCamera';
import schema from '../../../../schema/parted-scene-1.schema.json';

// The shared fixture of schema/README.md ("Shared fixture"): two curves, C = 2, P = 5, 132 bytes.
const fixtureCurves: GroomCurves = {
  counts: Uint32Array.of(3, 2),
  positions: Float32Array.of(0, 0, 0, 0, .1, 0, 0, .2, .05, .1, 0, 0, .1, .1, 0),
  radii: Float32Array.of(.004, .003, .001, .002, .001),
  rootUv: Float32Array.of(.25, .5, .75, .5),
  seeds: Uint32Array.of(7, 42),
};

// The test runs under Node: the fixture is read and (only when missing) written with dynamic node:fs, which keeps the
// project free of Node typings.
async function fixtureFile() {
  const fs = await import(/* @vite-ignore */ ['node', 'fs'].join(':')) as {
    existsSync(path: string): boolean; mkdirSync(path: string, options: { recursive: boolean }): void;
    readFileSync(path: string): Uint8Array; writeFileSync(path: string, data: Uint8Array): void;
  };
  // vitest runs with apps/web as the working directory.
  const cwd = (globalThis as unknown as { process: { cwd(): string } }).process.cwd().split('\\').join('/');
  return { fs, file: `${cwd}/../../schema/fixtures/groom-small.bin` };
}

describe('groom.bin encoder', () => {
  it('writes the fixture of schema/README.md byte for byte', async () => {
    const bytes = encodeGroom(fixtureCurves);
    expect(bytes.length).toBe(132);
    const view = new DataView(bytes.buffer);
    expect(String.fromCharCode(...bytes.subarray(0, 4))).toBe('PGRM');
    expect([4, 8, 12, 16].map(offset => view.getUint32(offset, true))).toEqual([1, 2, 5, 0]);
    expect([20, 24].map(offset => view.getUint32(offset, true))).toEqual([3, 2]);
    // positions start at 28, radii at 28 + 60, root UV at 88 + 20, seeds at 108 + 16
    expect(view.getFloat32(28 + 4 * 8, true)).toBeCloseTo(.05, 7);
    expect(view.getFloat32(28 + 4 * 13, true)).toBeCloseTo(.1, 7);
    expect(view.getFloat32(88, true)).toBeCloseTo(.004, 7);
    expect(view.getFloat32(88 + 4 * 4, true)).toBeCloseTo(.001, 7);
    expect(view.getFloat32(108, true)).toBeCloseTo(.25, 7);
    expect(view.getFloat32(108 + 4 * 2, true)).toBeCloseTo(.75, 7);
    expect(view.getUint32(124, true)).toBe(7);
    expect(view.getUint32(128, true)).toBe(42);

    const { fs, file } = await fixtureFile();
    if (!fs.existsSync(file)) {
      fs.mkdirSync(file.slice(0, file.lastIndexOf('/')), { recursive: true });
      fs.writeFileSync(file, bytes);
    }
    expect(Array.from(fs.readFileSync(file))).toEqual(Array.from(bytes));
  });

  it('exports the knots of a groom as 15-point curves in world space', () => {
    const groom = allocateGroom(3);
    for (let i = 0; i < 3 * strandPoints; i++) groom.knots.set([i * .01, 1 + i * .001, -2, .0005 + i * 1e-5], i * 4);
    const curves = groomCurves(groom, 3, new THREE.Matrix4(), [0, 1, 0]);
    expect(curves.counts).toEqual(new Uint32Array(3).fill(strandPoints));
    expect(curves.radii.length).toBe(3 * strandPoints);
    expect(Array.from(curves.positions.subarray(0, 3))).toEqual([0, Math.fround(1), -2]);
    expect(curves.radii[strandPoints]).toBeCloseTo(.0005 + strandPoints * 1e-5, 8);
    expect(Array.from(curves.seeds)).toEqual([0, 1, 2]);
    const moved = groomCurves(groom, 3, new THREE.Matrix4().makeTranslation(0, 0, 5), [0, 1, 0]);
    expect(moved.positions[2]).toBeCloseTo(3, 6);
    expect(groomCurves(groom, 2, new THREE.Matrix4(), [0, 1, 0]).counts.length).toBe(2);
    expect(encodeGroom(curves).length).toBe(20 + 16 * 3 + 16 * 3 * strandPoints);
  });
});

describe('UV unwrapping', () => {
  const sphere = new THREE.SphereGeometry(1, 24, 16);
  const unwrap = () => unwrapSpherical(sphere.attributes.position.array, sphere.attributes.normal.array, sphere.index!.array, [0, 0, 0]);

  it('puts the front at u = .5 and the poles at the ends of v', () => {
    expect(sphericalUv(0, 0, 1, [0, 0, 0])).toEqual([.5, .5]);
    expect(sphericalUv(0, 1, 0, [0, 0, 0])[1]).toBe(0);
    expect(sphericalUv(0, -1, 0, [0, 0, 0])[1]).toBe(1);
    expect(sphericalUv(1, 0, 0, [0, 0, 0])[0]).toBeCloseTo(.75, 6);
  });

  it('splits only the seam triangles and leaves no triangle spanning more than half the texture', () => {
    const { positions, uvs, indices, originalVertices, seamTriangles, unresolvedTriangles } = unwrap();
    expect(seamTriangles).toBeGreaterThan(0);
    expect(unresolvedTriangles).toBe(0);
    for (let t = 0; t < indices.length; t += 3) {
      const u = [0, 1, 2].map(k => uvs[indices[t + k] * 2]);
      expect(Math.max(...u) - Math.min(...u)).toBeLessThanOrEqual(.5);
    }
    const added = positions.length / 3 - originalVertices;
    expect(added).toBeGreaterThan(0);
    expect(added).toBeLessThanOrEqual(seamTriangles * 3);
    expect(indices.length).toBe(sphere.index!.count);
    // Every added vertex is a seam copy: same position as an original vertex, u shifted by one.
    for (let v = originalVertices; v < positions.length / 3; v++) {
      expect(uvs[v * 2]).toBeGreaterThanOrEqual(1);
      expect(uvs[v * 2]).toBeLessThanOrEqual(1.5);
    }
  });

  it('adds no vertices to a mesh that does not cross the seam', () => {
    const flat = unwrapSpherical([0, 0, 1, .5, 0, 1, 0, .5, 1], [0, 0, 1, 0, 0, 1, 0, 0, 1], [0, 1, 2], [0, 0, 0]);
    expect(flat.positions.length / 3).toBe(3);
    expect(flat.seamTriangles).toBe(0);
  });
});

describe('texture gutter', () => {
  it('grows the valid texels by the requested number of pixels and wraps horizontally', () => {
    const size = 32;
    const rgba = new Uint8Array(size * size * 4);
    for (let y = 8; y < 24; y++) {
      for (let x = 0; x < 2; x++) rgba.set([200, 100, 50, 255], (y * size + x) * 4);
    }
    const added = dilateTexels(rgba, size, 3);
    expect(added).toBeGreaterThan(0);
    const at = (x: number, y: number) => Array.from(rgba.subarray((y * size + x) * 4, (y * size + x) * 4 + 4));
    expect(at(4, 16)).toEqual([200, 100, 50, 255]);
    expect(at(5, 16)[3]).toBe(0);
    expect(at(size - 3, 16)).toEqual([200, 100, 50, 255]);
    expect(at(size - 4, 16)[3]).toBe(0);
    expect(at(1, 6)[3]).toBe(255);
    expect(at(1, 4)[3]).toBe(0);
  });
});

describe('scene.json', () => {
  const input = {
    commit: 'abc123', subjectId: 'demo', synthetic: true,
    files: [{ path: 'geometry.glb', sha256: '0'.repeat(64), bytes: 10 }, { path: 'skin_head.png', sha256: '1'.repeat(64), bytes: 20 }],
    nodes: ['head', 'ear_left'], hairColorLinear: [.1, .05, .02] as [number, number, number],
    curveCount: 4, pointCount: 60, detail: 'standard',
    cameras: [{ name: 'front', yawDeg: 0, pitchDeg: 0, width: 800, height: 1000 }], near: .05, far: 30,
  };

  it('contains every key required by the schema and by its nested objects', () => {
    const scene = buildSceneJson(input) as Record<string, any>;
    const required = (node: any, value: any, where: string) => {
      for (const key of node.required ?? []) expect(value, `${where}.${key}`).toHaveProperty(key);
      for (const [key, child] of Object.entries<any>(node.properties ?? {})) {
        if (value?.[key] === undefined || typeof value[key] !== 'object' || value[key] === null) continue;
        if (Array.isArray(value[key])) {
          if (child.items?.required) value[key].forEach((item: any, i: number) => required(child.items, item, `${where}.${key}[${i}]`));
        } else if (child.required || child.properties) {
          required(child, value[key], `${where}.${key}`);
        }
      }
    };
    required(schema, scene, 'scene');
    expect(scene.schema).toBe('parted-scene/1');
    expect(scene.units).toEqual({ name: 'scene', meters_per_unit: null, meters_per_unit_status: 'unknown' });
    expect(scene.hair).toMatchObject({ hair_state: 'middle_part_cut', groom_file: 'groom.bin', curve_count: 4, point_count: 60, detail: 'standard' });
    expect(scene.nodes).toEqual([
      { name: 'head', material: 'skin', texture: 'skin_head.png' }, { name: 'ear_left', material: 'skin', texture: 'skin_ear_left.png' },
    ]);
    expect(scene.materials.hair).toMatchObject({ model: 'chiang', parametrization: 'color', color_linear: [.1, .05, .02], ior: 1.55 });
    expect(Object.keys(scene).sort()).toEqual([...schema.required, 'geometry_file'].sort());
  });

  it('writes the stage lights and a camera built like the bench views', () => {
    const scene = buildSceneJson(input);
    expect(scene.lights).toHaveLength(3);
    const key = scene.lights[1] as { direction_to_light: number[]; intensity: number };
    expect(Math.hypot(...key.direction_to_light)).toBeCloseTo(1, 6);
    expect(key.direction_to_light[0]).toBeCloseTo(-3 / Math.hypot(...stageLightSpecs.key.position), 6);
    expect(key.intensity).toBe(2.45);
    const camera = sceneCamera({ name: 'right', yawDeg: 90, pitchDeg: 0, width: 800, height: 1000 }, .05, 30);
    expect(camera.fov_y_deg).toBe(cameraFovDeg);
    expect(camera.target).toEqual([...cameraTarget]);
    expect(camera.position[0]).toBeLessThan(-3);
    expect(camera.position[1]).toBeCloseTo(cameraTarget[1], 6);
    expect(() => sceneCamera({ name: 'Bad Name', yawDeg: 0, pitchDeg: 0, width: 10, height: 10 }, .05, 30)).toThrow();
    expect(() => buildSceneJson({ ...input, nodes: ['Head'] })).toThrow();
    expect(() => buildSceneJson({ ...input, files: [{ path: '../x.png', sha256: '0'.repeat(64), bytes: 1 }] })).toThrow();
  });

  it('writes v2 photo cameras, estimated units and _CONFIDENCE node metadata conforming to schema', () => {
    const intr = intrinsicsFromFocal35(26, 960, 1280, 'exif', 0.03);
    const pose = poseFromYawPitch(90, 0, 4.2, [0, 0.603, -0.1]);
    const photoCam = { role: 'right', pose, intrinsics: intr, width: 960, height: 1280 };
    const camJson = photoCameraJson(photoCam, 0.05, 30);
    expect(camJson).toMatchObject({
      name: 'photo_right', kind: 'photo', source_photo_role: 'right',
      intrinsics_status: 'exif', focal_px: intr.fx, width: 960, height: 1280,
    });
    expect(camJson.yaw_deg).toBeCloseTo(90, 4);
    expect(camJson.pitch_deg).toBeCloseTo(0, 4);

    const scene = buildSceneJson({
      ...input,
      metersPerUnit: 0.165,
      photoCameras: [photoCam],
      confidenceNodes: ['head'],
    }) as Record<string, any>;

    expect(scene.units).toEqual({ name: 'scene', meters_per_unit: 0.165, meters_per_unit_status: 'estimated' });
    expect(scene.nodes).toEqual([
      { name: 'head', material: 'skin', texture: 'skin_head.png', confidence_attribute: '_CONFIDENCE' },
      { name: 'ear_left', material: 'skin', texture: 'skin_ear_left.png' },
    ]);
    expect(scene.cameras).toHaveLength(2);
    expect(scene.cameras[1]).toMatchObject({
      name: 'photo_right', kind: 'photo', source_photo_role: 'right', intrinsics_status: 'exif', focal_px: intr.fx,
    });

    const checkRequired = (node: any, value: any, where: string) => {
      for (const key of node.required ?? []) expect(value, `${where}.${key}`).toHaveProperty(key);
      for (const [key, child] of Object.entries<any>(node.properties ?? {})) {
        if (value?.[key] === undefined || typeof value[key] !== 'object' || value[key] === null) continue;
        if (Array.isArray(value[key])) {
          if (child.items?.required) value[key].forEach((item: any, i: number) => checkRequired(child.items, item, `${where}.${key}[${i}]`));
        } else if (child.required || child.properties) {
          checkRequired(child, value[key], `${where}.${key}`);
        }
      }
    };
    checkRequired(schema, scene, 'scene');
  });
});
