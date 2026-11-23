import * as THREE from 'three';
import { meshGeometry } from './head';
import type { Scalp } from './head';
import { hairPreset } from './hairProfile';
import type { HairProfile } from './hairProfile';
import { clamp, mix } from './vision';

type Preset = ReturnType<typeof hairPreset>;
const tau = Math.PI * 2;

function seededRandom() {
  let seed = 7219;
  return () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
}

function smooth(a: number, b: number, value: number) {
  const t = clamp((value - a) / (b - a));
  return t * t * (3 - 2 * t);
}

function onScalp(scalp: Scalp, u: number, v: number, lift: number) {
  return new THREE.Vector3(
    scalp.x + Math.sin(u) * (scalp.rx + lift),
    scalp.y + Math.cos(u) * Math.cos(v) * (scalp.ry + lift * 1.13),
    scalp.z + Math.cos(u) * Math.sin(v) * (scalp.rz + lift * 1.26),
  );
}

function crown(scalp: Scalp, preset: Preset, color: THREE.Color, skin: THREE.Color) {
  const points: THREE.Vector3[] = [];
  const triangles: number[] = [];
  const colors: number[] = [];
  const uv: number[] = [];
  const rows = 72;
  const columns = 100;
  for (let y = 0; y <= rows; y++) {
    const q = y / rows;
    for (let x = 0; x <= columns; x++) {
      const u = mix(-1.43, 1.43, x / columns);
      const side = Math.abs(u);
      const v = mix(-1.64 + .13 * smooth(.3, 1.43, side), .92 + .19 * smooth(.1, 1.12, side), q);
      const falloff = Math.sin(Math.PI * x / columns) ** .84;
      const front = smooth(-.45, .86, v);
      const split = 1 - Math.exp(-side * 13);
      const waves = .007 * Math.sin(27 * v + 4.2 * side + 1.3 * Math.sin(u * 8))
        + .005 * Math.sin(94 * v - side);
      const edge = smooth(0, .15, q) * smooth(0, .14, falloff);
      const lift = mix(-.021, .016 + falloff * (.021 + .039 * front * split) * preset.volume + waves, edge);
      points.push(onScalp(scalp, u, v, lift));
      uv.push(x / columns, q);
      const part = Math.exp(-side * 84) * smooth(.59, 1, q) * .67;
      const tone = color.clone().multiplyScalar(.43 + .23 * falloff + waves * 11).lerp(skin, part);
      colors.push(tone.r, tone.g, tone.b);
      if (!x || !y) continue;
      const i = y * (columns + 1) + x;
      const j = i - columns - 1;
      triangles.push(j - 1, j, i, j - 1, i, i - 1);
    }
  }
  const geometry = meshGeometry(points, triangles);
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  const grain = document.createElement('canvas');
  grain.width = 256;
  grain.height = 512;
  const context = grain.getContext('2d')!;
  const textureData = context.createImageData(256, 512);
  const random = seededRandom();
  const bands = Array.from({ length: 1024 }, random);
  for (let y = 0; y < 512; y++) {
    for (let x = 0; x < 256; x++) {
      const u = Math.abs(x / 128 - 1);
      const strand = y + 130 * Math.sin(u * 1.7) + 22 * Math.sin(u * 4.4) + 45;
      const fine = mix(bands[Math.floor(strand)], bands[Math.ceil(strand)], strand % 1);
      const brightness = 159 + 71 * fine + 18 * random();
      const pixel = (y * 256 + x) * 4;
      textureData.data.set([brightness, brightness, brightness, 255], pixel);
    }
  }
  context.putImageData(textureData, 0, 0);
  const texture = new THREE.CanvasTexture(grain);
  texture.anisotropy = 8;
  return new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({
    map: texture, bumpMap: texture, bumpScale: .004,
    vertexColors: true, roughness: .85, side: THREE.DoubleSide,
  }));
}

function fibreAtlas() {
  const canvas = document.createElement('canvas');
  canvas.width = 192;
  canvas.height = 512;
  const context = canvas.getContext('2d')!;
  const random = seededRandom();
  for (let i = 0; i < 156; i++) {
    const x = (i + random()) * canvas.width / 156;
    const s = x / canvas.width - .5;
    const length = .59 + random() * .41;
    const brightness = Math.round(mix(113, 252, random() ** 1.5));
    context.strokeStyle = `rgb(${brightness} ${brightness} ${brightness} / ${.55 + random() * .45})`;
    context.lineWidth = .6 + random() * 1.7;
    context.lineCap = 'round';
    context.beginPath();
    context.moveTo(x, 512);
    for (let t = 1; t <= 24; t++) {
      const u = t / 24;
      const sway = Math.sin(u * 8 + i * .31) * (1 + 4.5 * u);
      context.lineTo(x - s * u * 17 + sway, 512 * (1 - u * length));
    }
    context.stroke();
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.anisotropy = 8;
  return texture;
}

function locks(scalp: Scalp, preset: Preset, color: THREE.Color) {
  const random = seededRandom();
  const points: THREE.Vector3[] = [];
  const triangles: number[] = [];
  const colors: number[] = [];
  const uv: number[] = [];
  const fibres: number[] = [];
  const samples = preset.turns > 2 ? 40 : 29;
  const facets = 5;
  const stride = facets * 2;
  const curly = preset.turns >= 1.4;
  const warm = color.clone().lerp(new THREE.Color('#956546'), .08);
  const dark = color.clone().multiplyScalar(.44);

  function addLock(side: number, v: number, layer: number, fringe: boolean) {
    const jitter = random() - .5;
    const phase = random() * tau;
    const root = Math.max(v < -.40 ? -.19 : .012,
      .027 + layer * .17 + jitter * .22 + (v < -.40 ? -.1 * random() : 0));
    const endU = Math.min(1.31, (fringe ? mix(.62, 1.14, random()) : mix(.68, 1.31, random())) * preset.spread);
    const length = (fringe ? .071 : .040) * preset.volume + layer * .017;
    const crest = fringe ? .047 + .074 * random() : .026 + .036 * random();
    const width = (curly ? .022 : .026) * preset.fibre * (.67 + random() * .78);
    const tilt = (random() - .58) * (fringe ? .42 : .62);
    const tone = dark.clone().lerp(warm, .10 + random() * .87);
    const deform = (t: number) => {
      const f = Math.sin(Math.PI * t);
      const fall = Math.pow(t, 1.28);
      // The front locks crest away from the forehead before hanging beside it.
      const u = side * mix(root, endU, fall);
      const back = 1 - smooth(-1.15, -.34, v);
      const sweep = fringe ? crest * Math.sin(Math.PI * t * 1.42) + .13 * t * preset.fall
        : (.071 + jitter * .17) * f - (.087 + layer * .047 + .18 * back) * t;
      const lift = .019 + (length * Math.sin(Math.PI * t ** .67) + (.031 + layer * .013) * f) * (1 - .48 * back);
      const point = onScalp(scalp, u, v + sweep + tilt * t, lift);
      const spin = tau * preset.turns * (t + jitter * .11) + phase;
      const envelope = smooth(.04, .51, t) * (1 - .20 * t);
      const radius = preset.wave * envelope * (.62 + layer * .32 + Math.abs(jitter) * .38);
      const wave = Math.sin(spin);
      const zigzag = preset.type === '4B' ? Math.asin(wave) * .6366 : wave;
      point.x += side * radius * zigzag;
      point.y += radius * (curly ? Math.cos(spin) : wave * .65);
      point.z += radius * Math.cos(spin + .52) * (fringe ? 1.2 : .72);
      if (fringe) {
        point.z += crest * f * .64;
        point.y -= .041 * fall * preset.fall;
      }
      return point;
    };

    const start = points.length;
    const last: number[][] = [];
    const strandCount = curly ? 6 : 8;
    const strayPhase = random() * tau;
    for (let i = 0; i <= samples; i++) {
      const t = i / samples;
      const point = deform(t);
      const axis = deform(clamp(t + .014)).sub(deform(clamp(t - .014))).normalize();
      const up = point.clone().sub(new THREE.Vector3(scalp.x, scalp.y, scalp.z)).normalize();
      const across = axis.clone().cross(up).normalize();
      up.crossVectors(across, axis).normalize();
      const taper = Math.sin(Math.PI * (.10 + .90 * t)) ** .65;
      const radius = Math.max(.0009, width * taper * (1 - .46 * t));
      const thickness = radius * (curly ? .62 : .40);
      const highlight = .78 + .24 * Math.sin(Math.PI * t) + .045 * Math.sin(t * 24 + phase);
      for (let layer = 0; layer < 2; layer++) {
        for (let k = 0; k < facets; k++) {
          const edge = k / (facets - 1);
          const s = edge * 2 - 1;
          const bend = Math.sqrt(Math.max(0, 1 - s * s));
          points.push(point.clone().addScaledVector(across, s * radius * (layer ? .72 : 1))
            .addScaledVector(up, thickness * (layer ? s * .86 - .23 : bend - .40)));
          uv.push(edge, t);
          const shade = highlight * (.81 + .19 * bend);
          colors.push(tone.r * shade, tone.g * shade, tone.b * shade);
          if (!i || !k) continue;
          const current = start + i * stride + layer * facets + k;
          const previous = current - stride;
          triangles.push(previous - 1, previous, current - 1, previous, current, current - 1);
        }
      }
      for (let k = 0; k < strandCount; k++) {
        const a = mix(.21, Math.PI - .21, k / (strandCount - 1));
        const loose = .0044 * Math.sin(t * 15 + k * .56 + strayPhase) + .0019 * Math.sin(t * 39 + k);
        const b = point.clone().addScaledVector(across, radius * Math.cos(a) * 1.025 + loose)
          .addScaledVector(up, thickness * Math.sin(a) * .83 + .001 + Math.max(0, loose) * 1.4);
        const values = [b.x, b.y, b.z];
        if (i) fibres.push(...last[k], ...values);
        last[k] = values;
      }
    }
  }

  for (const side of [-1, 1]) {
    for (let layer = 0; layer < 4; layer++) {
      for (let i = 0; i < 26; i++) addLock(side, mix(-1.46, .72, (i + random()) / 26), layer * .47, false);
      for (let i = 0; i < 11; i++) addLock(side, mix(.60, .99, (i + random()) / 11), layer * .49, true);
    }
  }
  const geometry = meshGeometry(points, triangles);
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({
    map: fibreAtlas(), alphaTest: .23, vertexColors: true, roughness: .71, side: THREE.DoubleSide,
  }));
  const strandGeometry = new THREE.BufferGeometry();
  strandGeometry.setAttribute('position', new THREE.Float32BufferAttribute(fibres, 3));
  const lines = new THREE.LineSegments(strandGeometry, new THREE.LineBasicMaterial({
    color: warm, opacity: .33, transparent: true, depthWrite: false,
  }));
  return [mesh, lines] as const;
}

export function middlePart(scalp: Scalp, color: THREE.Color, skin: THREE.Color, profile: HairProfile) {
  const group = new THREE.Group();
  const preset = hairPreset(profile);
  const base = crown(scalp, preset, color, skin);
  const [groom, fibres] = locks(scalp, preset, color);
  const pieces = [base, groom, fibres];
  group.add(...pieces);
  return {
    group,
    dispose() {
      base.material.map?.dispose();
      groom.material.map?.dispose();
      for (const piece of pieces) {
        piece.material.dispose();
        piece.geometry.dispose();
      }
    },
  };
}
