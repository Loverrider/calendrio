// parted-scene/1 export (contract: schema/parted-scene-1.schema.json and schema/README.md).
// Only reachable from the benchmark hook (?bench); the live viewer never calls the export or bake code.
import * as THREE from 'three';
import { strandPoints, type GroomData } from './groom';
import { benchCameraPosition, cameraFovDeg, cameraTarget, homeDistanceFor, type Vec3 } from './benchCamera';
import { cameraCenter, yawPitchFromPose, type Intrinsics, type Pose } from './geometry/camera';
import { computeVertexConfidence, type ConfidenceView } from './geometry/confidence';

// The stage lights, shared by the live viewer (scene.ts) and the scene export. Directional lights aim at the origin.
export const stageLightSpecs = {
  hemisphere: { sky: '#fff5e8', ground: '#b38a67', intensity: 2.3 },
  key: { color: '#fff0d5', intensity: 2.45, position: [-3, 4, 4] as Vec3 },
  fill: { color: '#eeeac6', intensity: 2.8, position: [2, 2.1, -3] as Vec3 },
};

const nodePattern = /^[a-z0-9_]+$/;
const pathPattern = /^[A-Za-z0-9_./-]+$/;
const bakeSize = 4096;
const gutter = 8;
const previewSize = 1024;

// ---------------------------------------------------------------- UV unwrapping

// Spherical mapping around `center`: u follows atan2(x, z) (seam at the back, u = .5 at the front), v is the polar angle
// from +y (v = 0 at the top of the image, the glTF convention).
export function sphericalUv(x: number, y: number, z: number, center: readonly number[]): [number, number] {
  const dx = x - center[0], dy = y - center[1], dz = z - center[2];
  const r = Math.hypot(dx, dy, dz);
  return [Math.atan2(dx, dz) / (2 * Math.PI) + .5, r > 0 ? Math.acos(Math.max(-1, Math.min(1, dy / r))) / Math.PI : .5];
}

export type Unwrapped = {
  positions: Float32Array; normals: Float32Array; uvs: Float32Array; indices: Uint32Array;
  originalVertices: number; seamTriangles: number; unresolvedTriangles: number;
};

// Unwraps an indexed mesh and splits the triangles that straddle the u seam: their vertices near u = 0 are duplicated
// with u + 1 (u in [1, 1.5]), so no triangle interpolates across the texture. Sample the texture with REPEAT wrapping.
// `unresolvedTriangles` counts the triangles that still span more than half of u (pole triangles).
export function unwrapSpherical(positions: ArrayLike<number>, normals: ArrayLike<number>, indices: ArrayLike<number>,
  center: readonly number[]): Unwrapped {
  const originalVertices = positions.length / 3;
  const pos = Array.from(positions);
  const nor = Array.from(normals);
  const uv: number[] = [];
  for (let i = 0; i < originalVertices; i++) {
    const [u, v] = sphericalUv(pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2], center);
    uv.push(u, v);
  }
  const shifted = new Map<number, number>();
  const wrapped = (vertex: number) => {
    let copy = shifted.get(vertex);
    if (copy === undefined) {
      copy = pos.length / 3;
      pos.push(pos[vertex * 3], pos[vertex * 3 + 1], pos[vertex * 3 + 2]);
      nor.push(nor[vertex * 3], nor[vertex * 3 + 1], nor[vertex * 3 + 2]);
      uv.push(uv[vertex * 2] + 1, uv[vertex * 2 + 1]);
      shifted.set(vertex, copy);
    }
    return copy;
  };
  const out: number[] = [];
  let seamTriangles = 0;
  let unresolvedTriangles = 0;
  for (let t = 0; t < indices.length; t += 3) {
    const tri = [indices[t], indices[t + 1], indices[t + 2]];
    const us = tri.map(vertex => uv[vertex * 2]);
    const order = [0, 1, 2].sort((a, b) => us[a] - us[b]);
    const s = order.map(i => us[i]);
    if (s[2] - s[0] > .5) {
      const gaps = [s[1] - s[0], s[2] - s[1], 1 - (s[2] - s[0])];
      const largest = gaps.indexOf(Math.max(...gaps));
      // largest === 2: the plain range is already the shortest arc (a triangle spanning a pole); nothing to split.
      if (largest !== 2) {
        // The triangle crosses the seam: the vertices before the widest gap move to u + 1.
        for (let k = 0; k <= largest; k++) tri[order[k]] = wrapped(tri[order[k]]);
        seamTriangles++;
      }
    }
    // Pole triangles can still span more than half of the texture: they cannot be fixed by splitting.
    const span = tri.map(vertex => uv[vertex * 2]);
    if (Math.max(...span) - Math.min(...span) > .5 + 1e-6) unresolvedTriangles++;
    out.push(...tri);
  }
  return {
    positions: Float32Array.from(pos), normals: Float32Array.from(nor), uvs: Float32Array.from(uv), indices: Uint32Array.from(out),
    originalVertices, seamTriangles, unresolvedTriangles,
  };
}

// ---------------------------------------------------------------- texture gutter

// Grows the valid texels (alpha >= 128) outwards by `iterations` pixels, averaging the valid neighbours. The image wraps
// horizontally (u is periodic) and not vertically. Edits `rgba` in place; returns the number of texels added.
export function dilateTexels(rgba: Uint8Array | Uint8ClampedArray, size: number, iterations = gutter) {
  const state = new Uint8Array(size * size);
  for (let i = 0; i < state.length; i++) state[i] = rgba[i * 4 + 3] >= 128 ? 1 : 0;
  let added = 0;
  for (let pass = 1; pass <= iterations; pass++) {
    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        const index = y * size + x;
        if (state[index]) continue;
        let r = 0, g = 0, b = 0, n = 0;
        for (let dy = -1; dy <= 1; dy++) {
          const ny = y + dy;
          if (ny < 0 || ny >= size) continue;
          for (let dx = -1; dx <= 1; dx++) {
            const neighbour = ny * size + (x + dx + size) % size;
            const value = state[neighbour];
            if (value < 1 || value > pass) continue;
            r += rgba[neighbour * 4]; g += rgba[neighbour * 4 + 1]; b += rgba[neighbour * 4 + 2];
            n++;
          }
        }
        if (!n) continue;
        rgba[index * 4] = Math.round(r / n); rgba[index * 4 + 1] = Math.round(g / n); rgba[index * 4 + 2] = Math.round(b / n);
        rgba[index * 4 + 3] = 255;
        state[index] = pass + 1;
        added++;
      }
    }
  }
  return added;
}

function flipRows(rgba: Uint8Array, size: number) {
  const row = size * 4;
  const swap = new Uint8Array(row);
  for (let y = 0; y < size >> 1; y++) {
    const a = y * row, b = (size - 1 - y) * row;
    swap.set(rgba.subarray(a, a + row));
    rgba.copyWithin(a, b, b + row);
    rgba.set(swap, b);
  }
}

// ---------------------------------------------------------------- groom.bin

export type GroomCurves = { counts: Uint32Array; positions: Float32Array; radii: Float32Array; rootUv: Float32Array; seeds: Uint32Array };

// The GPU shader interpolates the 15 knots of a strand with a uniform Catmull-Rom spline (tension .5, end points
// reflected); the knots are exported unchanged as the curve control points. The seed is the strand (instance) index.
export function groomCurves(groom: GroomData, count: number, toWorld: THREE.Matrix4, uvCenter: readonly number[]): GroomCurves {
  const curves = Math.min(groom.count, count);
  const points = curves * strandPoints;
  const identity = toWorld.equals(new THREE.Matrix4());
  const scale = toWorld.getMaxScaleOnAxis();
  const out: GroomCurves = {
    counts: new Uint32Array(curves).fill(strandPoints), positions: new Float32Array(points * 3), radii: new Float32Array(points),
    rootUv: new Float32Array(curves * 2), seeds: new Uint32Array(curves),
  };
  const p = new THREE.Vector3();
  for (let id = 0; id < curves; id++) {
    for (let knot = 0; knot < strandPoints; knot++) {
      const source = (id * strandPoints + knot) * 4;
      const target = id * strandPoints + knot;
      p.set(groom.knots[source], groom.knots[source + 1], groom.knots[source + 2]);
      if (!identity) p.applyMatrix4(toWorld);
      out.positions[target * 3] = p.x; out.positions[target * 3 + 1] = p.y; out.positions[target * 3 + 2] = p.z;
      out.radii[target] = groom.knots[source + 3] * (identity ? 1 : scale);
      if (!knot) {
        const [u, v] = sphericalUv(p.x, p.y, p.z, uvCenter);
        out.rootUv[id * 2] = u; out.rootUv[id * 2 + 1] = v;
      }
    }
    out.seeds[id] = id;
  }
  return out;
}

// schema/README.md "groom.bin": little-endian, no padding, size = 20 + 16 C + 16 P.
export function encodeGroom(curves: GroomCurves): Uint8Array {
  const C = curves.counts.length;
  const P = curves.radii.length;
  const bytes = new Uint8Array(20 + 16 * C + 16 * P);
  const view = new DataView(bytes.buffer);
  bytes.set([0x50, 0x47, 0x52, 0x4d]);
  view.setUint32(4, 1, true);
  view.setUint32(8, C, true);
  view.setUint32(12, P, true);
  view.setUint32(16, 0, true);
  let offset = 20;
  for (const value of curves.counts) { view.setUint32(offset, value, true); offset += 4; }
  for (const value of curves.positions) { view.setFloat32(offset, value, true); offset += 4; }
  for (const value of curves.radii) { view.setFloat32(offset, value, true); offset += 4; }
  for (const value of curves.rootUv) { view.setFloat32(offset, value, true); offset += 4; }
  for (const value of curves.seeds) { view.setUint32(offset, value, true); offset += 4; }
  return bytes;
}

// ---------------------------------------------------------------- scene.json

export type SceneCameraRequest = { name: string; yawDeg: number; pitchDeg: number; width: number; height: number };
export type SceneFileEntry = { path: string; sha256: string; bytes: number };

export function sceneCamera(request: SceneCameraRequest, near: number, far: number) {
  const { name, yawDeg, pitchDeg, width, height } = request;
  if (!nodePattern.test(name)) throw new Error(`Nome camera non valido: ${name}`);
  if (![yawDeg, pitchDeg].every(Number.isFinite) || !Number.isInteger(width) || !Number.isInteger(height) || width < 1 || height < 1) {
    throw new Error(`Parametri camera non validi: ${name}`);
  }
  return {
    name, yaw_deg: yawDeg, pitch_deg: pitchDeg,
    position: benchCameraPosition(yawDeg, pitchDeg, homeDistanceFor(width / height)),
    target: [...cameraTarget] as Vec3, up: [0, 1, 0] as Vec3, fov_y_deg: cameraFovDeg, width, height, near, far,
  };
}

// Geometry v2: a camera fitted to one of the input photos (scene.json cameras[] with kind "photo").
export type PhotoCamera = {
  role: string; pose: Pose; intrinsics: Intrinsics; width: number; height: number;
  // true where the pixel (u, v) of the photo belongs to the subject (used for the vertex confidence).
  mask?: (u: number, v: number) => boolean;
};

export function photoCameraJson(camera: PhotoCamera, near: number, far: number) {
  const position = cameraCenter(camera.pose);
  const { R } = camera.pose;
  const distance = Math.hypot(position[0] - cameraTarget[0], position[1] - cameraTarget[1], position[2] - cameraTarget[2]);
  const { yawDeg, pitchDeg } = yawPitchFromPose(camera.pose, [...cameraTarget] as Vec3);
  const name = `photo_${camera.role}`;
  if (!nodePattern.test(name)) throw new Error(`Nome camera non valido: ${name}`);
  return {
    name, kind: 'photo' as const, source_photo_role: camera.role, intrinsics_status: camera.intrinsics.status,
    focal_px: camera.intrinsics.fy, yaw_deg: yawDeg, pitch_deg: pitchDeg,
    position: position as Vec3,
    // The optical axis is the third row of R; the camera "down" is the second row (OpenCV), so up is its opposite.
    target: [0, 1, 2].map(i => position[i] + R[6 + i] * distance) as Vec3,
    up: [-R[3], -R[4], -R[5]] as Vec3,
    fov_y_deg: 2 * Math.atan(camera.height / 2 / camera.intrinsics.fy) * 180 / Math.PI,
    width: camera.width, height: camera.height, near, far,
  };
}

export type SceneJsonInput = {
  commit: string; subjectId: string; synthetic: boolean; notes?: string;
  // Geometry v2 only.
  metersPerUnit?: number; photoCameras?: PhotoCamera[]; confidenceNodes?: string[];
  files: SceneFileEntry[]; nodes: string[]; hairColorLinear: [number, number, number];
  curveCount: number; pointCount: number; detail: string; cameras: SceneCameraRequest[]; near: number; far: number;
};

const directional = (light: { color: string; intensity: number; position: Vec3 }) => {
  const length = Math.hypot(...light.position);
  return {
    type: 'directional' as const, color_srgb: light.color, intensity: light.intensity,
    direction_to_light: light.position.map(value => value / length) as Vec3,
  };
};

export function buildSceneJson(input: SceneJsonInput) {
  const { hemisphere, key, fill } = stageLightSpecs;
  for (const node of input.nodes) if (!nodePattern.test(node)) throw new Error(`Nome nodo non valido: ${node}`);
  for (const file of input.files) if (!pathPattern.test(file.path) || file.path.startsWith('/') || file.path.includes('..')) {
    throw new Error(`Percorso file non valido: ${file.path}`);
  }
  return {
    schema: 'parted-scene/1' as const,
    generator: {
      app: 'parted-web' as const, commit: input.commit, subject_id: input.subjectId, synthetic: input.synthetic,
      ...(input.notes ? { notes: input.notes } : {}),
    },
    units: input.metersPerUnit
      ? { name: 'scene' as const, meters_per_unit: input.metersPerUnit, meters_per_unit_status: 'estimated' as const }
      : { name: 'scene' as const, meters_per_unit: null, meters_per_unit_status: 'unknown' as const },
    axes: { up: '+Y' as const, face_forward: '+Z' as const, handedness: 'right' as const },
    color: { working_space: 'linear-rec709' as const, texture_encoding: 'srgb' as const, output_transform: 'srgb-standard' as const },
    files: input.files,
    nodes: input.nodes.map(name => ({
      name, material: 'skin' as const, texture: `skin_${name}.png`,
      ...(input.confidenceNodes?.includes(name) ? { confidence_attribute: '_CONFIDENCE' as const } : {}),
    })),
    geometry_file: 'geometry.glb' as const,
    materials: {
      skin: { model: 'photo_emission' as const, status: 'estimated' as const },
      hair: {
        model: 'chiang' as const, parametrization: 'color' as const, color_linear: input.hairColorLinear,
        roughness_longitudinal: .3, roughness_azimuthal: .3, ior: 1.55, cuticle_tilt_deg: 2, status: 'estimated' as const,
      },
    },
    hair: {
      engine: 'fibres' as const, hair_state: 'middle_part_cut' as const, groom_file: 'groom.bin' as const,
      curve_count: input.curveCount, point_count: input.pointCount, detail: input.detail,
    },
    cameras: [
      ...input.cameras.map(camera => sceneCamera(camera, input.near, input.far)),
      ...(input.photoCameras ?? []).map(camera => photoCameraJson(camera, input.near, input.far)),
    ],
    lights: [
      { type: 'hemisphere' as const, sky_color_srgb: hemisphere.sky, ground_color_srgb: hemisphere.ground, intensity: hemisphere.intensity },
      directional(key), directional(fill),
    ],
    background: { transparent: true as const },
  };
}

export async function sha256Hex(bytes: Uint8Array) {
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  return Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('');
}

// ---------------------------------------------------------------- bake + export (browser only)

export type ExportableHead = {
  // Geometry v2 only: the fitted photo cameras and the estimated metric scale.
  v2?: { photoCameras: PhotoCamera[]; metersPerUnit?: { metersPerUnit: number; sigmaRel: number; interval: [number, number]; irisDiameterUnits: number } };
  group: THREE.Group;
  fibreColor: THREE.Color;
  skinMeshes(): THREE.Mesh[];
  bakeMaterial(source: THREE.ShaderMaterial): THREE.ShaderMaterial;
};

export type SceneExportParams = {
  renderer: THREE.WebGLRenderer;
  head: ExportableHead;
  groom: GroomData;
  detail: string;
  cameras: SceneCameraRequest[];
  near: number; far: number;
  commit: string; subjectId: string; synthetic: boolean;
  // Already encoded files (the web reference renders), listed in scene.json; not returned again.
  extraFiles?: Record<string, Uint8Array>;
};

function bakeTexture(renderer: THREE.WebGLRenderer, material: THREE.ShaderMaterial, geometry: THREE.BufferGeometry) {
  const size = Math.min(bakeSize, renderer.capabilities.maxTextureSize);
  const target = new THREE.WebGLRenderTarget(size, size, {
    type: THREE.UnsignedByteType, format: THREE.RGBAFormat, depthBuffer: false, samples: 0,
    minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, generateMipmaps: false,
  });
  const mesh = new THREE.Mesh(geometry, material);
  mesh.frustumCulled = false;
  const scene = new THREE.Scene();
  scene.add(mesh);
  const camera = new THREE.Camera();
  const previous = renderer.getRenderTarget();
  const clearColor = renderer.getClearColor(new THREE.Color());
  const clearAlpha = renderer.getClearAlpha();
  const autoClear = renderer.autoClear;
  const rgba = new Uint8Array(size * size * 4);
  try {
    renderer.setRenderTarget(target);
    renderer.setClearColor(0x000000, 0);
    renderer.autoClear = false;
    renderer.clear();
    // Seam triangles use u in [1, 2): the second pass wraps them back into the image.
    for (const shift of [0, -1]) {
      material.uniforms.partedShift.value = shift;
      renderer.render(scene, camera);
    }
    renderer.readRenderTargetPixels(target, 0, 0, size, size, rgba);
    if (renderer.getContext().isContextLost() || renderer.getContext().getError() !== renderer.getContext().NO_ERROR) {
      throw new Error('Bake della texture incompleto.');
    }
  } finally {
    renderer.autoClear = autoClear;
    renderer.setRenderTarget(previous);
    renderer.setClearColor(clearColor, clearAlpha);
    target.dispose();
  }
  // readRenderTargetPixels returns the bottom row first; the bake already writes v top-down, so flip once for the PNG.
  flipRows(rgba, size);
  const added = dilateTexels(rgba, size);
  return { rgba, size, added };
}

async function encodePng(rgba: Uint8Array, size: number) {
  const canvas = new OffscreenCanvas(size, size);
  canvas.getContext('2d')!.putImageData(new ImageData(new Uint8ClampedArray(rgba.buffer, rgba.byteOffset, rgba.length), size, size), 0, 0);
  const png = new Uint8Array(await (await canvas.convertToBlob({ type: 'image/png' })).arrayBuffer());
  const preview = document.createElement('canvas');
  preview.width = preview.height = Math.min(previewSize, size);
  const context = preview.getContext('2d')!;
  context.imageSmoothingQuality = 'high';
  context.drawImage(canvas, 0, 0, preview.width, preview.height);
  return { png, preview };
}

function v2Notes(v2: NonNullable<ExportableHead['v2']>) {
  const scale = v2.metersPerUnit;
  return ' Geometry v2 (perspective multi-view fit): cameras with kind "photo" are the fitted cameras of the three construction photos '
    + '(intrinsics from EXIF 35 mm equivalent when present, else a 50 mm +-40% prior; principal point at the centre, no distortion). '
    + (scale
      ? `meters_per_unit is estimated from the iris diameter (11.7 +- 0.5 mm): ${scale.metersPerUnit.toPrecision(5)} m/unit, 95% interval `
        + `[${scale.interval[0].toPrecision(5)}, ${scale.interval[1].toPrecision(5)}] (relative sigma ${(scale.sigmaRel * 100).toFixed(1)}%). `
      : 'meters_per_unit could not be estimated (iris landmarks missing). ')
    + 'Skull (ellipsoid and rear profile), ears and neck are estimated, not observed: _CONFIDENCE is 2 where two or more photos see the vertex, '
    + '1 for one photo, 0 where the surface is only estimated. '
    + 'In the joint fit the skull silhouette residual is one-sided on every boundary (profile pitch is estimated from the acquisition prior, not observed); rear profile and crown height are unprojected with the fitted perspective cameras (hair-aware margin where the silhouette edge is hair).';
}

export async function exportSceneFiles(params: SceneExportParams): Promise<Record<string, Uint8Array>> {
  const { renderer, head, groom } = params;
  head.group.updateWorldMatrix(true, true);
  const files: Record<string, Uint8Array> = {};
  const nodes: string[] = [];
  const exportScene = new THREE.Scene();
  const centers = new Map<string, number[]>();
  const stats: string[] = [];
  type Prepared = { mesh: THREE.Mesh; name: string; center: number[]; unwrapped: Unwrapped };
  const prepared: Prepared[] = [];
  for (const mesh of head.skinMeshes()) {
    const name = mesh.name;
    if (!nodePattern.test(name) || prepared.some(entry => entry.name === name)) throw new Error(`Nome del nodo non valido o duplicato: "${name}"`);
    mesh.updateWorldMatrix(true, false);
    const world = mesh.geometry.clone().applyMatrix4(mesh.matrixWorld);
    world.computeBoundingBox();
    const center = world.boundingBox!.getCenter(new THREE.Vector3()).toArray();
    const unwrapped = unwrapSpherical(world.attributes.position.array, world.attributes.normal.array, world.index!.array, center);
    world.dispose();
    prepared.push({ mesh, name, center, unwrapped });
  }
  // Geometry v2: per-vertex confidence (photos that observed the vertex, 2 = two or more), with every skin mesh as occluder.
  const confidence = new Map<string, Float32Array>();
  if (head.v2) {
    const offsets: number[] = [];
    const positions: number[] = [], indices: number[] = [], normals: number[] = [];
    for (const { unwrapped } of prepared) {
      offsets.push(positions.length / 3);
      const base = positions.length / 3;
      for (let i = 0; i < unwrapped.positions.length; i++) { positions.push(unwrapped.positions[i]); normals.push(unwrapped.normals[i]); }
      for (let i = 0; i < unwrapped.indices.length; i++) indices.push(unwrapped.indices[i] + base);
    }
    const views: ConfidenceView[] = head.v2.photoCameras.map(camera => ({
      pose: camera.pose, intrinsics: camera.intrinsics, width: camera.width, height: camera.height, mask: camera.mask,
    }));
    const result = computeVertexConfidence(positions, indices, views, normals);
    prepared.forEach(({ name, unwrapped }, i) => {
      confidence.set(name, Float32Array.from(result.confidence.subarray(offsets[i], offsets[i] + unwrapped.positions.length / 3)));
    });
  }
  for (const { mesh, name, center, unwrapped } of prepared) {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(unwrapped.positions, 3));
    geometry.setAttribute('normal', new THREE.BufferAttribute(unwrapped.normals, 3));
    geometry.setAttribute('uv', new THREE.BufferAttribute(unwrapped.uvs, 2));
    const values = confidence.get(name);
    // glTF custom vertex attributes start with an underscore: three writes the attribute name upper-cased (_CONFIDENCE).
    if (values) geometry.setAttribute('_confidence', new THREE.BufferAttribute(values, 1));
    geometry.setIndex(new THREE.BufferAttribute(unwrapped.indices, 1));
    const bakeMaterial = head.bakeMaterial(mesh.material as THREE.ShaderMaterial);
    let baked: ReturnType<typeof bakeTexture>;
    try {
      baked = bakeTexture(renderer, bakeMaterial, geometry);
    } finally {
      bakeMaterial.dispose();
    }
    const { png, preview } = await encodePng(baked.rgba, baked.size);
    files[`skin_${name}.png`] = png;
    stats.push(`${name}: ${baked.size}px, ${unwrapped.originalVertices}+${unwrapped.positions.length / 3 - unwrapped.originalVertices} vertices, `
      + `${unwrapped.seamTriangles} seam triangles, ${unwrapped.unresolvedTriangles} unresolved, ${baked.added} gutter texels`);
    const texture = new THREE.CanvasTexture(preview);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.flipY = false;
    texture.wrapS = THREE.RepeatWrapping;
    const exported = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ map: texture, name: `skin_${name}` }));
    exported.name = name;
    exportScene.add(exported);
    nodes.push(name);
    centers.set(name, center);
  }
  if (!nodes.length) throw new Error('Nessuna mesh della pelle da esportare.');
  const { GLTFExporter } = await import('three/addons/exporters/GLTFExporter.js');
  files['geometry.glb'] = new Uint8Array(await new GLTFExporter().parseAsync(exportScene, { binary: true }) as ArrayBuffer);
  exportScene.traverse(object => {
    if (!(object instanceof THREE.Mesh)) return;
    object.geometry.dispose();
    const material = object.material as THREE.MeshBasicMaterial;
    material.map?.dispose();
    material.dispose();
  });

  const rootCenter = centers.get('head');
  if (!rootCenter) throw new Error('Manca il nodo "head" per la UV delle radici.');
  const curves = groomCurves(groom, groom.count, head.group.matrixWorld, rootCenter);
  files['groom.bin'] = encodeGroom(curves);

  const reference = params.extraFiles ?? {};
  const entries: SceneFileEntry[] = [];
  for (const [path, bytes] of [...Object.entries(files), ...Object.entries(reference)]) {
    entries.push({ path, sha256: await sha256Hex(bytes), bytes: bytes.length });
  }
  const color = head.fibreColor;
  const scene = buildSceneJson({
    commit: params.commit, subjectId: params.subjectId, synthetic: params.synthetic,
    notes: 'Skin UVs: spherical around the node bbox centre, u in [0, 1.5] with REPEAT wrapping (seam triangles use u + 1), v top-down. '
      + 'groom.bin: 15 control points per curve, uniform Catmull-Rom (tension .5, reflected end points) as in the web shader; '
      + 'root UV = spherical UV of the head node; seed = strand index. geometry.glb embeds 1024 px previews of the textures. '
      + `Bake: ${stats.join('; ')}.`
      + (head.v2 ? v2Notes(head.v2) : ''),
    metersPerUnit: head.v2?.metersPerUnit?.metersPerUnit, photoCameras: head.v2?.photoCameras,
    confidenceNodes: confidence.size ? [...confidence.keys()] : undefined,
    files: entries, nodes, hairColorLinear: [color.r, color.g, color.b].map(value => Math.max(0, Math.min(1, value))) as [number, number, number],
    curveCount: curves.counts.length, pointCount: curves.radii.length, detail: params.detail,
    cameras: params.cameras, near: params.near, far: params.far,
  });
  files['scene.json'] = new TextEncoder().encode(JSON.stringify(scene, null, 2));
  return files;
}
