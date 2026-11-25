import * as THREE from 'three';
import { analyze, clamp, mix, rowAt } from './vision';
import type { Profile, Scan } from './vision';
import { project as projectPoint, type Vec3 as Point3 } from './geometry/camera';
import type { GeometryV2 } from './geometry/fitScan';
import { crownTopRayY, profileSilhouetteEdgeZ } from './geometry/silhouette';

type Inputs = Awaited<ReturnType<typeof analyze>>;
const rim = [356, 389, 251, 284, 332, 297, 338, 10, 109, 67, 103, 54, 21, 162, 127, 234, 93, 132, 58, 172, 136, 150, 149, 176, 148, 152, 377, 400, 378, 379, 365, 397, 288, 361, 323, 454];
const midline = [152, 175, 199, 200, 18, 17, 0, 164, 2, 1, 4, 5, 195, 197, 168, 6, 9, 151, 10];

function smooth(a: number, b: number, x: number) {
  const t = clamp((x - a) / (b - a));
  return t * t * (3 - 2 * t);
}

export function meshGeometry(points: THREE.Vector3[], indices: number[]) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(points.flatMap(p => p.toArray()), 3));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return geometry;
}

function frontFit(scan: Scan, canonical: number[][]) {
  const points = scan.landmarks!;
  const { width, height } = scan.canvas;
  const roll = Math.atan2((points[263].y - points[33].y) * height, (points[263].x - points[33].x) * width);
  const cos = Math.cos(roll);
  const sin = Math.sin(roll);
  const chin = points[152];
  const dx = (points[10].x - chin.x) * width;
  const dy = (points[10].y - chin.y) * height;
  const unit = dx * sin - dy * cos;
  const sideDepth = (points[234].z + points[454].z) / 2;
  const xCenter = (points[10].x + points[152].x + points[1].x * 2) / 4;
  const vertices = canonical.map((reference, i) => {
    const x = (points[i].x - xCenter) * width;
    const y = (points[i].y - chin.y) * height;
    const estimated = (sideDepth - points[i].z) * width / unit;
    const prior = (reference[2] + 2.435867) / 17.665156;
    return new THREE.Vector3((x * cos + y * sin) / unit, (x * sin - y * cos) / unit, mix(prior, estimated, .66) + .04);
  });
  const top = clamp((chin.y - scan.top) * height / unit - .025, 1.12, 1.46);
  const projectX = new THREE.Vector3(cos * unit / width, sin * unit / width, xCenter);
  const projectY = new THREE.Vector3(-sin * unit / height, cos * unit / height, 1 - chin.y);
  return { vertices, top, projectX, projectY };
}

// Landmarks of the v1 front fit in the v1 scene frame: the placement target of the v2 geometry (never its shape).
export function referenceLandmarks(front: Scan, canonical: number[][]): Point3[] {
  return frontFit(front, canonical).vertices.map(v => [v.x, v.y, v.z] as Point3);
}

function profileFit(profile: Profile, nose: THREE.Vector3, top: number) {
  const { scan, direction, noseX, noseY } = profile;
  const sy = (noseY - scan.top) / (top + .025 - nose.y);
  const sx = sy * scan.canvas.height / scan.canvas.width;
  const y0 = noseY + nose.y * sy;
  const x0 = noseX - direction * nose.z * sx;
  return {
    scan,
    projectX: new THREE.Vector3(direction * sx, 0, x0),
    projectY: new THREE.Vector3(0, sy, 1 - y0),
    edge(y: number, front: boolean) {
      const row = rowAt(scan, y0 - y * sy);
      if (!row) return undefined;
      const useRight = front === (direction === 1);
      return ((useRight ? row.right : row.left) - x0) / (direction * sx);
    },
  };
}

function faceDepths(vertices: THREE.Vector3[], sides: ReturnType<typeof profileFit>[]) {
  const line = midline.map(index => vertices[index].clone()).sort((a, b) => a.y - b.y);
  const contour = line.map((point, i) => {
    const edges = sides.map(side => side.edge(point.y, true)).filter((z): z is number => z !== undefined);
    const delta = edges.length ? edges.reduce((sum, z) => sum + z, 0) / edges.length - point.z : 0;
    return { y: point.y, delta: clamp(delta, -.115, .115) * (i ? 1 : .55) };
  });
  for (const vertex of vertices) {
    const j = contour.findIndex(point => point.y > vertex.y);
    if (j < 1) continue;
    const a = contour[j - 1];
    const b = contour[j];
    const adjustment = mix(a.delta, b.delta, (vertex.y - a.y) / Math.max(.001, b.y - a.y));
    vertex.z += adjustment * .58 * Math.exp(-14 * vertex.x * vertex.x);
  }
}

export type Scalp = { x: number; y: number; z: number; rx: number; ry: number; rz: number };

function completeHead(vertices: THREE.Vector3[], indices: number[], scalp: Scalp, rearAt: (y: number) => number, throat: number) {
  const points = [...vertices];
  const faces = [...indices];
  let previous = rim;
  const cy = (scalp.y + scalp.ry - .040) / 2;
  const ry = scalp.y + scalp.ry - cy;
  const ringAngles = rim.map(index => {
    const point = vertices[index];
    return Math.atan2(point.x / scalp.rx, (point.y - .53) / .51);
  });
  const bridge = (next: number[]) => {
    for (let i = 0; i < rim.length; i++) {
      const j = (i + 1) % rim.length;
      faces.push(previous[i], next[i], previous[j], previous[j], next[i], next[j]);
    }
    previous = next;
  };
  const boundary = ringAngles.map((angle, i) => {
    const x = Math.sin(angle) * scalp.rx * (1 - .12 * Math.max(0, -Math.cos(angle)));
    const jaw = smooth(.16, .89, -Math.cos(angle));
    const y = cy + Math.cos(angle) * ry + jaw * (.065 + .065 * Math.abs(Math.sin(angle)));
    const z = mix(scalp.z + .04 * Math.cos(angle) + .03 * Math.abs(vertices[rim[i]].x), throat - .09, jaw);
    return new THREE.Vector3(x, y, z);
  });
  for (let layer = 1; layer <= 12; layer++) {
    const t = layer / 12;
    const next = boundary.map((point, i) => {
      const from = vertices[rim[i]];
      const position = from.clone().lerp(point, t);
      const jaw = smooth(.12, .92, -Math.cos(ringAngles[i]));
      position.z = mix(from.z, point.z, mix(Math.sin(t * Math.PI / 2), t, jaw * .78));
      position.x += Math.sin(t * Math.PI) * .04 * Math.sin(ringAngles[i]);
      position.y -= jaw * .068 * Math.sin(t * Math.PI);
      return points.push(position) - 1;
    });
    bridge(next);
  }
  for (let layer = 1; layer <= 12; layer++) {
    const angle = Math.PI / 2 * layer / 13;
    const next = boundary.map(point => {
      const y = cy + (point.y - cy) * Math.cos(angle);
      const nape = mix(scalp.z - scalp.rz * .44, rearAt(y), smooth(.04, .54, y));
      const z = mix(point.z, nape, Math.sin(angle));
      return points.push(new THREE.Vector3(point.x * Math.cos(angle), y, z)) - 1;
    });
    bridge(next);
  }
  const pole = points.push(new THREE.Vector3(0, cy, rearAt(cy))) - 1;
  for (let i = 0; i < rim.length; i++) faces.push(previous[i], pole, previous[(i + 1) % rim.length]);
  const geometry = meshGeometry(points, faces);
  return geometry;
}

function photoTexture(scan: Scan) {
  const canvas = scan.canvas;
  const ctx = canvas.getContext('2d')!;
  const frame = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const tone = [0, 0, 0];
  const hair = [[], [], []] as number[][];
  let samples = 0;
  const isSkin = (x: number, y: number) => {
    const value = scan.mask[clamp(y, 0, scan.height - 1) * scan.width + clamp(x, 0, scan.width - 1)];
    return value === 2 || value === 3;
  };
  const forehead: Array<{ y: number; color: number[] } | undefined> = [];
  const landmarks = scan.landmarks;
  if (landmarks) {
    const left = Math.min(landmarks[33].x, landmarks[263].x);
    const right = Math.max(landmarks[33].x, landmarks[263].x);
    const maxY = Math.floor((landmarks[10].y + landmarks[168].y) / 2 * scan.height);
    for (let x = Math.floor(left * scan.width); x < Math.ceil(right * scan.width); x++) {
      for (let y = Math.ceil(scan.top * scan.height); y < maxY; y++) {
        if (!isSkin(x, y) || !isSkin(x, y + 3) || !isSkin(x, y + 6)) continue;
        const px = Math.floor((x + .5) * canvas.width / scan.width);
        const py = Math.floor((y + 4) * canvas.height / scan.height);
        const color = [0, 0, 0];
        for (let dy = -2; dy <= 2; dy++) {
          const index = ((py + dy) * canvas.width + px) * 4;
          for (let c = 0; c < 3; c++) color[c] += frame.data[index + c] / 5;
        }
        forehead[x] = { y, color };
        break;
      }
    }
  }
  for (let y = 0; y < canvas.height; y++) {
    const my = Math.floor(y * scan.height / canvas.height);
    for (let x = 0; x < canvas.width; x++) {
      const index = (y * canvas.width + x) * 4;
      const mx = Math.floor(x * scan.width / canvas.width);
      const label = scan.mask[my * scan.width + mx];
      const nearSkin = Number(isSkin(mx - 2, my)) + Number(isSkin(mx + 2, my)) + Number(isSkin(mx, my - 2)) + Number(isSkin(mx, my + 2));
      const face = isSkin(mx, my);
      frame.data[index + 3] = face ? 115 + 35 * nearSkin : label === 1 ? 0 : nearSkin >= 3 ? 175 : 0;
      const fill = forehead[mx];
      if (label === 1 && fill && my <= fill.y && fill.y - my < scan.height * .12) {
        const fade = 1 - smooth(.024, .12, (fill.y - my) / scan.height);
        for (let c = 0; c < 3; c++) frame.data[index + c] = fill.color[c];
        frame.data[index + 3] = 243 * fade;
      }
      if (x % 8 || y % 8) continue;
      if (label === 3 && nearSkin === 4 && my / scan.height < scan.top + (scan.bottom - scan.top) * .69) {
        for (let c = 0; c < 3; c++) tone[c] += frame.data[index + c];
        samples++;
      }
      if (label === 1 && nearSkin === 0 && frame.data[index + 3] === 0) {
        for (let c = 0; c < 3; c++) hair[c].push(frame.data[index + c]);
      }
    }
  }
  ctx.putImageData(frame, 0, 0);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 8;
  const skin = samples ? tone.map(channel => channel / samples / 255) : [.65, .45, .34];
  const color = hair[0].length
    ? hair.map(channel => channel.sort((a, b) => a - b)[Math.floor(channel.length * .62)] / 255)
    : [.20, .137, .09];
  return {
    texture,
    hairSamples: hair[0].length,
    tone: new THREE.Color(skin[0], skin[1], skin[2]).convertSRGBToLinear(),
    hair: new THREE.Color(color[0], color[1], color[2]).convertSRGBToLinear(),
  };
}

type Projection = { projectX: THREE.Vector3; projectY: THREE.Vector3 };
// v2: per photo, the matrix that maps a scene point to (u_tex w, v_tex w, w, 1), with the 3x4 camera P = K [R | t] in pixels.
export type PhotoMatrices = [THREE.Matrix4, THREE.Matrix4, THREE.Matrix4];

function skinMaterial(fit: Projection & { vertices: THREE.Vector3[] }, sides: Projection[], textures: ReturnType<typeof photoTexture>[], scalp: Scalp, earZ: number, earLayer = false,
  matrices?: PhotoMatrices) {
  const [front, right, left] = textures;
  const balance = (side: THREE.Color) => new THREE.Vector3(
    clamp(front.tone.r / Math.max(.001, side.r), .65, 1.6),
    clamp(front.tone.g / Math.max(.001, side.g), .65, 1.6),
    clamp(front.tone.b / Math.max(.001, side.b), .65, 1.6),
  );
  return new THREE.ShaderMaterial({
    uniforms: {
      frontMap: { value: front.texture }, rightMap: { value: right.texture }, leftMap: { value: left.texture },
      frontX: { value: fit.projectX }, frontY: { value: fit.projectY },
      rightX: { value: sides[0].projectX }, rightY: { value: sides[0].projectY },
      leftX: { value: sides[1].projectX }, leftY: { value: sides[1].projectY },
      tone: { value: front.tone }, rightBalance: { value: balance(right.tone) }, leftBalance: { value: balance(left.tone) },
      scalpCenter: { value: new THREE.Vector3(scalp.x, scalp.y, scalp.z) },
      scalpRadii: { value: new THREE.Vector3(scalp.rx, scalp.ry, scalp.rz) },
      hairTone: { value: front.hair },
      legacyTaper: { value: 0 },
      scalpShadow: { value: null },
      scalpShadowMatrix: { value: new THREE.Matrix4() },
      scalpShadowEnabled: { value: 0 },
      frontP: { value: matrices?.[0] ?? new THREE.Matrix4() }, rightP: { value: matrices?.[1] ?? new THREE.Matrix4() }, leftP: { value: matrices?.[2] ?? new THREE.Matrix4() },
      browY: { value: (fit.vertices[105].y + fit.vertices[334].y) / 2 },
      earZ: { value: earZ }, earLayer: { value: Number(earLayer) },
    },
    ...(matrices ? { defines: { PARTED_PROJECTIVE: '' } } : {}),
    vertexShader: /* glsl */ `
      #ifdef PARTED_BAKE
      uniform float partedShift;
      #endif
      varying vec3 surface;
      varying vec3 direction;
      void main() {
        surface = (modelMatrix * vec4(position, 1.0)).xyz;
        direction = normalize(mat3(modelMatrix) * normal);
        #ifdef PARTED_BAKE
        // Scene export only: rasterise into UV space (v runs top-down); partedShift wraps seam triangles.
        gl_Position = vec4((uv.x + partedShift) * 2.0 - 1.0, 1.0 - 2.0 * uv.y, 0.0, 1.0);
        #else
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        #endif
      }
    `,
    fragmentShader: /* glsl */ `
      uniform sampler2D frontMap, rightMap, leftMap;
      uniform vec3 frontX, frontY, rightX, rightY, leftX, leftY;
      uniform mat4 frontP, rightP, leftP;
      uniform vec3 tone, rightBalance, leftBalance;
      uniform vec3 scalpCenter, scalpRadii, hairTone;
      uniform float browY, earZ, earLayer, legacyTaper;
      uniform sampler2D scalpShadow;
      uniform mat4 scalpShadowMatrix;
      uniform float scalpShadowEnabled;
      varying vec3 surface;
      varying vec3 direction;

      vec4 photo(sampler2D map, vec3 px, vec3 py, vec3 coord) {
        vec2 uv = vec2(dot(px, coord), dot(py, coord));
        vec4 color = texture2D(map, uv);
        color.a *= smoothstep(0.0, .012, min(min(uv.x, uv.y), min(1.0 - uv.x, 1.0 - uv.y)));
        return color;
      }

      #ifdef PARTED_PROJECTIVE
      // Perspective photo: P maps the scene point to (u w, v w, w); points behind the camera see nothing.
      vec4 photoP(sampler2D map, mat4 P, vec3 world) {
        vec4 h = P * vec4(world, 1.0);
        vec2 uv = h.xy / max(h.z, 1e-6);
        vec4 color = texture2D(map, uv);
        color.a *= step(1e-6, h.z) * smoothstep(0.0, .012, min(min(uv.x, uv.y), min(1.0 - uv.x, 1.0 - uv.y)));
        return color;
      }
      #endif

      void main() {
        vec3 n = normalize(direction);
        #ifdef PARTED_PROJECTIVE
        vec4 f = photoP(frontMap, frontP, surface);
        vec4 r = photoP(rightMap, rightP, surface);
        vec4 l = photoP(leftMap, leftP, surface);
        #else
        vec4 f = photo(frontMap, frontX, frontY, vec3(surface.xy, 1.0));
        vec4 r = photo(rightMap, rightX, rightY, vec3(surface.zy, 1.0));
        vec4 l = photo(leftMap, leftX, leftY, vec3(surface.zy, 1.0));
        #endif
        float central = 1.0 - smoothstep(.55, .93, abs(surface.x) / scalpRadii.x);
        float frontFacing = smoothstep(-.14, .68, n.z);
        float wf = f.a * max(frontFacing, central * smoothstep(.0, .19, surface.z)) * 1.65
          * max(earLayer, smoothstep(earZ + .05, earZ + .23, surface.z));
        float wr = r.a * smoothstep(.1, .85, -n.x) * (1.0 - central * .97);
        float wl = l.a * smoothstep(.1, .85, n.x) * (1.0 - central * .97);
        float earArea = length((surface.zy - vec2(earZ + .043, .536)) / vec2(.135, .191));
        float earMask = max(earLayer, smoothstep(.63, 1.23, earArea));
        float browBand = exp(-92.0 * (surface.y - browY) * (surface.y - browY));
        float pinBrow = browBand * smoothstep(.22, .46, surface.z) * f.a * (1.0 - earLayer);
        wf += pinBrow * 2.05;
        wr *= earMask * (1.0 - pinBrow * .95);
        wl *= earMask * (1.0 - pinBrow * .95);
        float fallback = max(.013, .43 - wf - wr - wl);
        vec3 color = (f.rgb * wf + r.rgb * rightBalance * wr + l.rgb * leftBalance * wl + tone * fallback) / (wf + wr + wl + fallback);
        vec3 q = (surface - scalpCenter) / scalpRadii;
        float perimeter = mix(.55, .97, smoothstep(-.55, .56, q.z))
          + .03 * cos(8.0 * q.z) - .025 * smoothstep(.65, 1.0, abs(q.x));
        float taper = smoothstep(perimeter - .115, perimeter + .075, surface.y)
          * (1.0 - smoothstep(.43, .80, q.z)) * (1.0 - earLayer);
        #ifdef PARTED_BAKE
        // Bake: the projected photo colour only, in sRGB; no stage light, scalp shadow or legacy taper.
        gl_FragColor = vec4(mix(color * 12.92, 1.055 * pow(max(color, vec3(.0031308)), vec3(1.0 / 2.4)) - .055,
          step(vec3(.0031308), color)), 1.0);
        #else
        float grain = fract(sin(dot(floor(surface * 420.0), vec3(127.1, 311.7, 61.4))) * 43758.5453);
        color = mix(color, hairTone * (.62 + .52 * grain), legacyTaper * taper * (.63 + .33 * grain));
        float light = .80 + .24 * max(0.0, dot(n, normalize(vec3(-.32, .57, 1.0))));
        light += .1 * max(0.0, dot(n, normalize(vec3(.7, .5, -.55))));
        if (scalpShadowEnabled > .5) {
          vec3 uvz = (scalpShadowMatrix * vec4(surface, 1.0)).xyz * .5 + .5;
          if (all(greaterThan(uvz, vec3(0.0))) && all(lessThan(uvz, vec3(1.0)))) {
            vec4 slabs = texture2D(scalpShadow, uvz.xy);
            vec4 inFront = clamp(uvz.z * 4.0 - vec4(.16, 1.16, 2.16, 3.16), 0.0, 1.0);
            float boundary = mix(.42, 1.01, smoothstep(-.44, .58, q.z));
            float scalpOnly = smoothstep(boundary, boundary + .085, surface.y);
            light *= 1.0 - scalpOnly * .68 * (1.0 - exp(-4.2 * dot(slabs, inFront)));
          }
        }
        gl_FragColor = vec4(color * light, 1.0);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
        #endif
      }
    `,
  });
}

function attachments(material: THREE.Material, earMaterial: THREE.Material, scalp: Scalp, faceWidth: number, earZ: number, throat: number) {
  const group = new THREE.Group();
  const neckPoints: THREE.Vector3[] = [];
  const neckIndices: number[] = [];
  const count = 64;
  const back = scalp.z - scalp.rz * .45;
  const center = (throat + back) / 2;
  for (let ring = 0; ring < 11; ring++) {
    const t = ring / 10;
    const radius = faceWidth * (.82 - .18 * Math.sin(t * Math.PI * .83));
    for (let i = 0; i < count; i++) {
      const angle = i / count * Math.PI * 2;
      const face = Math.cos(angle);
      const height = mix(-.3, .262 - .217 * face, t);
      const depth = mix((throat - back) / 2 + .04, (throat - back) / 2 + .055, t)
        - .057 * Math.sin(t * Math.PI) * (face > 0 ? 1 : .45)
        + .048 * smooth(.45, 1, t) * Math.max(0, -face);
      neckPoints.push(new THREE.Vector3(Math.sin(angle) * radius, height, center + face * depth));
      if (ring) {
        const current = ring * count + i;
        const next = ring * count + (i + 1) % count;
        neckIndices.push(current - count, next - count, next, current - count, next, current);
      }
    }
  }
  const base = neckPoints.push(new THREE.Vector3(0, -.3, center)) - 1;
  for (let i = 0; i < count; i++) neckIndices.push(i, base, (i + 1) % count);
  const neck = new THREE.Mesh(meshGeometry(neckPoints, neckIndices), material);
  neck.name = 'neck';
  group.add(neck);
  for (const side of [-1, 1]) {
    const shape = new THREE.SphereGeometry(1, 36, 26);
    const points = shape.attributes.position;
    for (let i = 0; i < points.count; i++) {
      const x = points.getX(i);
      const y = points.getY(i);
      const z = points.getZ(i);
      const bowl = Math.max(0, x * side) * Math.exp(-4.8 * (y * y + z * z));
      points.setXYZ(i, side * faceWidth * .99 + x * .082 - side * bowl * .039, .535 + y * .171, earZ + z * .10 - y * .038);
    }
    shape.computeVertexNormals();
    // The subject's right side is -x (the face looks towards +z).
    const ear = new THREE.Mesh(shape, earMaterial);
    ear.name = side < 0 ? 'ear_right' : 'ear_left';
    group.add(ear);
  }
  return group;
}

// v2: the 3x4 camera P = K [R | t] of a photo as the matrix of the shader (see PhotoMatrices).
function photoMatrix(geometry: GeometryV2, index: number, width: number, height: number) {
  const { R, t } = geometry.poses[index];
  const { fx, fy, cx, cy } = geometry.intrinsics[index];
  const row = (f: number, c: number, i: number): number[] => [f * R[i * 3] + c * R[6], f * R[i * 3 + 1] + c * R[7], f * R[i * 3 + 2] + c * R[8], f * t[i] + c * t[2]];
  const p0 = row(fx, cx, 0), p1 = row(fy, cy, 1), p2 = [R[6], R[7], R[8], t[2]];
  const m = new THREE.Matrix4();
  m.set(
    p0[0] / width, p0[1] / width, p0[2] / width, p0[3] / width,
    p2[0] - p1[0] / height, p2[1] - p1[1] / height, p2[2] - p1[2] / height, p2[3] - p1[3] / height,
    p2[0], p2[1], p2[2], p2[3],
    0, 0, 0, 1,
  );
  return m;
}

export function buildHead({ front, right, left, topology }: Inputs, geometry?: GeometryV2) {
  let vertices: THREE.Vector3[];
  let scalp: Scalp;
  let rearAt: (y: number) => number;
  let earZ: number;
  let throat: number;
  let nose: THREE.Vector3;
  let projection: Projection & { vertices: THREE.Vector3[] };
  let sideProjections: Projection[];
  let matrices: PhotoMatrices | undefined;
  let photoProject: ((point: THREE.Vector3) => [number, number]) | undefined;
  let faceWidth: number;
  if (!geometry) {
    const fit = frontFit(front, topology.vertices);
    nose = fit.vertices[1].clone();
    const sides = [profileFit(right, nose, fit.top), profileFit(left, nose, fit.top)];
    ({ vertices } = fit);
    faceWidth = Math.abs(vertices[454].x - vertices[234].x) / 2;
    rearAt = (y: number) => {
      const values = sides.map(side => side.edge(y, false)).filter((z): z is number => z !== undefined);
      const ellipse = -.27 - .39 * Math.sqrt(Math.max(0, 1 - ((y - .63) / .77) ** 2));
      return values.length ? mix(ellipse, clamp(values.reduce((sum, z) => sum + z, 0) / values.length, -.87, -.18), .76) : ellipse;
    };
    const forehead = vertices[10].z;
    const back = rearAt(.70);
    scalp = {
      x: 0, y: .54, z: mix(back, forehead, .48),
      rx: faceWidth * 1.045, ry: fit.top - .54, rz: (forehead - back) / 2 + .035,
    };
    faceDepths(vertices, sides);
    earZ = mix(rearAt(.535), nose.z, .29);
    const throatEdges = sides.map(side => side.edge(-.19, true)).filter((z): z is number => z !== undefined);
    throat = throatEdges.length ? clamp(throatEdges.reduce((sum, z) => sum + z, 0) / throatEdges.length, -.02, .22) : .11;
    projection = fit;
    sideProjections = sides;
  } else {
    // v2: face from the fitted landmarks, rear/crown unprojected with the fitted perspective cameras, photos through P.
    vertices = geometry.landmarks.map(p => new THREE.Vector3(p[0], p[1], p[2]));
    nose = vertices[1].clone();
    faceWidth = Math.abs(vertices[454].x - vertices[234].x) / 2;
    const forehead = vertices[10].z;
    const chinY = vertices[152].y;
    const faceHeight = Math.max(.2, vertices[10].y - chinY);
    const profiles = [right, left];
    const edgeOf = (profile: Profile, i: number, y: number, frontSide: boolean, probeZ: number) =>
      profileSilhouetteEdgeZ({
        pose: geometry.poses[i + 1], intrinsics: geometry.intrinsics[i + 1],
        width: profile.scan.canvas.width, height: profile.scan.canvas.height,
        mask: profile.scan.mask, maskWidth: profile.scan.width, maskHeight: profile.scan.height,
        rowAt: yNorm => rowAt(profile.scan, yNorm), direction: profile.direction, y, frontSide, probeZ,
      });
    rearAt = (y: number) => {
      const t = (y - (chinY + .63 * faceHeight)) / (.77 * faceHeight);
      const ellipse = -.27 - .39 * Math.sqrt(Math.max(0, 1 - t * t));
      const values = profiles.map((profile, i) => {
        const hit = edgeOf(profile, i, y, false, -.35);
        return hit ? hit.z + (hit.hair ? .07 * faceHeight : 0) : undefined;
      }).filter((z): z is number => z !== undefined);
      return values.length ? mix(ellipse, clamp(values.reduce((sum, z) => sum + z, 0) / values.length, -.87, -.18), .76) : ellipse;
    };
    const back = rearAt(.70);
    const crownZ = mix(back, forehead, .48);
    const crownHit = crownTopRayY({
      pose: geometry.poses[0], intrinsics: geometry.intrinsics[0],
      width: front.canvas.width, height: front.canvas.height,
      mask: front.mask, maskWidth: front.width, maskHeight: front.height,
      topNorm: front.top, rowAt: yNorm => rowAt(front, yNorm), crownZ,
    });
    const fallbackTop = clamp(geometry.skull.cy + geometry.skull.b, 1.05, 1.55);
    const top = crownHit
      ? clamp(crownHit.y - (crownHit.hair ? .08 : .025) * faceHeight, chinY + 1.12 * faceHeight, chinY + 1.46 * faceHeight)
      : fallbackTop;
    scalp = {
      x: 0, y: .54, z: crownZ,
      rx: faceWidth * 1.045, ry: top - .54, rz: (forehead - back) / 2 + .035,
    };
    earZ = mix(rearAt(.535), nose.z, .29);
    const throatEdges = profiles.map((profile, i) => edgeOf(profile, i, -.19, true, .1)?.z).filter((z): z is number => z !== undefined);
    throat = throatEdges.length ? clamp(throatEdges.reduce((sum, z) => sum + z, 0) / throatEdges.length, -.02, .22) : .11;
    const zero = new THREE.Vector3();
    const [fw, fh] = [front.canvas.width, front.canvas.height];
    // Affine approximation of the front camera (v1 convention), only for code that has no perspective version.
    const at = (x: number, y: number) => projectPoint(geometry.intrinsics[0], geometry.poses[0], [x, y, nose.z]);
    const o = at(0, 0), ex = at(1, 0), ey = at(0, 1);
    projection = {
      projectX: new THREE.Vector3((ex[0] - o[0]) / fw, (ey[0] - o[0]) / fw, o[0] / fw),
      projectY: new THREE.Vector3(-(ex[1] - o[1]) / fh, -(ey[1] - o[1]) / fh, 1 - o[1] / fh),
      vertices,
    };
    sideProjections = [{ projectX: zero, projectY: zero }, { projectX: zero, projectY: zero }];
    const sizes = [front, right.scan, left.scan].map(scan => [scan.canvas.width, scan.canvas.height]);
    matrices = sizes.map(([w, h], i) => photoMatrix(geometry, i, w, h)) as PhotoMatrices;
    photoProject = point => {
      const [u, v] = projectPoint(geometry.intrinsics[0], geometry.poses[0], [point.x, point.y, point.z]);
      return [u / fw, v / fh];
    };
  }
  const textures = [front, right.scan, left.scan].map(photoTexture);
  const material = skinMaterial(projection, sideProjections, textures, scalp, earZ, false, matrices);
  const earMaterial = skinMaterial(projection, sideProjections, textures, scalp, earZ, true, matrices);
  const group = attachments(material, earMaterial, scalp, faceWidth, earZ, throat);
  const skull = new THREE.Mesh(completeHead(vertices, topology.indices, scalp, rearAt, throat), material);
  skull.name = 'head';
  group.add(skull);
  const palettes = textures.filter(texture => texture.hairSamples > 35).map(texture => texture.hair);
  const fibreColor = palettes.reduce((sum, color) => sum.add(color), new THREE.Color(0, 0, 0))
    .multiplyScalar(1 / Math.max(1, palettes.length));
  const scans = [front, right.scan, left.scan];
  const roles = ['front', 'right', 'left'] as const;
  return {
    group, scalp, skull, hairColor: textures[0].hair, skinColor: textures[0].tone,
    fibreColor: palettes.length ? fibreColor : textures[0].hair,
    frontView: { scan: front, projectX: projection.projectX, projectY: projection.projectY, project: photoProject },
    // Geometry v2 only (undefined for v1): what the scene export needs to describe the fit.
    v2: geometry ? {
      metersPerUnit: geometry.scale,
      similarity: geometry.similarity,
      report: geometry.fit,
      photoCameras: roles.map((role, i) => {
        const scan = scans[i];
        return {
          role, pose: geometry.poses[i], intrinsics: geometry.intrinsics[i], width: scan.canvas.width, height: scan.canvas.height,
          mask: (u: number, v: number) => {
            const x = Math.floor(u / scan.canvas.width * scan.width), y = Math.floor(v / scan.canvas.height * scan.height);
            const label = scan.mask[clamp(y, 0, scan.height - 1) * scan.width + clamp(x, 0, scan.width - 1)];
            return label >= 1 && label <= 3;
          },
        };
      }),
    } : undefined,
    // Scene export only: the skin meshes (node names are the mesh names) and a UV-space bake variant of their material.
    skinMeshes: () => group.children.filter((child): child is THREE.Mesh => child instanceof THREE.Mesh),
    bakeMaterial(source: THREE.ShaderMaterial) {
      return new THREE.ShaderMaterial({
        uniforms: { ...source.uniforms, partedShift: { value: 0 } },
        defines: { ...source.defines, PARTED_BAKE: '' },
        vertexShader: source.vertexShader, fragmentShader: source.fragmentShader,
        side: THREE.DoubleSide, depthTest: false, depthWrite: false,
      });
    },
    setLegacyTaper(enabled: boolean) { material.uniforms.legacyTaper.value = Number(enabled); },
    setScalpShadow(shadow?: { texture: THREE.Texture; matrix: THREE.Matrix4 }) {
      material.uniforms.scalpShadowEnabled.value = Number(!!shadow);
      material.uniforms.scalpShadow.value = shadow?.texture ?? null;
      if (shadow) material.uniforms.scalpShadowMatrix.value.copy(shadow.matrix);
    },
    dispose() {
      group.traverse(object => {
        if (object instanceof THREE.Mesh) object.geometry.dispose();
      });
      for (const { texture } of textures) texture.dispose();
      material.dispose();
      earMaterial.dispose();
    },
  };
}
