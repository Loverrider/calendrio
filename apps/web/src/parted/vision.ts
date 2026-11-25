import { FaceLandmarker, FilesetResolver, ImageSegmenter } from '@mediapipe/tasks-vision';
import type { NormalizedLandmark } from '@mediapipe/tasks-vision';
import { readExif, type ExifData } from './geometry/exif';
import { geometryV2 } from './geometry/mode';
import { keepHeadComponent } from './geometry/headMask';
import { benchEnabled } from './benchCamera';
import simdLoader from '../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_internal.js?url';
import simdBinary from '../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_internal.wasm?url';
import scalarLoader from '../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_nosimd_internal.js?url';
import scalarBinary from '../../node_modules/@mediapipe/tasks-vision/wasm/vision_wasm_nosimd_internal.wasm?url';

export const assets = `${import.meta.env.BASE_URL}parted/`;
export const angles = ['front', 'right', 'left'] as const;
export type Angle = typeof angles[number];
export type Photos = Record<Angle, File>;
export const demoUrl = (angle: Angle) => `${assets}demo-${angle}.webp`;
export const angleNames: Record<Angle, string> = {
  front: 'Frontale', right: 'Profilo destro', left: 'Profilo sinistro',
};

export const clamp = (value: number, min = 0, max = 1) => Math.max(min, Math.min(max, value));
export const mix = (a: number, b: number, t: number) => a + (b - a) * t;

type Topology = { vertices: number[][]; indices: number[] };
let models: Promise<{ face: FaceLandmarker; segmenter: ImageSegmenter; topology: Topology }> | undefined;

async function loadModels() {
  const simd = await FilesetResolver.isSimdSupported();
  const wasm = {
    wasmLoaderPath: simd ? simdLoader : scalarLoader,
    wasmBinaryPath: simd ? simdBinary : scalarBinary,
  };
  const [face, response] = await Promise.all([
    FaceLandmarker.createFromOptions(wasm, {
      baseOptions: { modelAssetPath: `${assets}face_landmarker.task` },
      numFaces: 2,
    }),
    fetch(`${assets}canonical-face.obj`),
  ]);
  const segmenter = await ImageSegmenter.createFromOptions(wasm, {
    baseOptions: { modelAssetPath: `${assets}segmenter.tflite` },
    outputCategoryMask: true,
    outputConfidenceMasks: false,
  }).catch(error => {
    face.close();
    throw error;
  });
  if (!response.ok) throw new Error('Risorse 3D locali non disponibili. Ricarica la pagina e riprova.');
  const topology: Topology = { vertices: [], indices: [] };
  for (const line of (await response.text()).split(/\r?\n/)) {
    if (line.startsWith('v ')) topology.vertices.push(line.trim().split(/\s+/).slice(1).map(Number));
    if (line.startsWith('f ')) topology.indices.push(...line.trim().split(/\s+/).slice(1).map(value => Number.parseInt(value, 10) - 1));
  }
  return { face, segmenter, topology };
}

function getModels() {
  models ??= loadModels().catch(() => {
    models = undefined;
    throw new Error('Impossibile caricare i modelli locali. Ricarica la pagina e riprova.');
  });
  return models;
}

export async function demoPhotos(): Promise<Photos> {
  const files = await Promise.all(angles.map(async angle => {
    const response = await fetch(demoUrl(angle));
    if (!response.ok) throw new Error('Foto demo non disponibili.');
    return new File([await response.blob()], `demo-${angle}.webp`, { type: 'image/webp' });
  }));
  return { front: files[0], right: files[1], left: files[2] };
}

async function decode(file: File, angle: Angle) {
  const image = await createImageBitmap(file, { imageOrientation: 'from-image' }).catch(() => {
    throw new Error(`${angleNames[angle]}. Usa un’immagine JPG, PNG o WebP leggibile.`);
  });
  try {
    if (Math.min(image.width, image.height) < 180) {
      throw new Error(`${angleNames[angle]}. Scegli una foto di almeno 180 pixel per lato.`);
    }
    const scale = Math.min(1, 1280 / Math.max(image.width, image.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(image.width * scale);
    canvas.height = Math.round(image.height * scale);
    canvas.getContext('2d')!.drawImage(image, 0, 0, canvas.width, canvas.height);
    return canvas;
  } finally {
    image.close();
  }
}

export type Bounds = { left: number; right: number };
export type Scan = {
  canvas: HTMLCanvasElement;
  landmarks: NormalizedLandmark[] | undefined;
  mask: Uint8Array;
  width: number;
  height: number;
  rows: Array<Bounds | undefined>;
  top: number;
  bottom: number;
  // EXIF of the original file (JPEG only; {} for other formats). Read only by the v2 geometry.
  exif?: ExifData;
};

function scan(canvas: HTMLCanvasElement, mask: Uint8Array, width: number, height: number, landmarks?: NormalizedLandmark[]): Scan {
  const rows: Scan['rows'] = [];
  let bottom = 0;
  for (let y = 0; y < height; y++) {
    let left = width;
    let right = -1;
    let count = 0;
    for (let x = 0; x < width; x++) {
      const value = mask[y * width + x];
      if (value < 1 || value > 3) continue;
      left = Math.min(left, x);
      right = x;
      count++;
    }
    rows.push(count > width * .055 ? { left: left / width, right: right / width } : undefined);
    if (rows[y]) bottom = (y + 1) / height;
  }
  return {
    canvas, landmarks, mask, width, height, rows,
    top: rows.findIndex((row, i) => row && rows[i + 1] && rows[i + 2]) / height,
    bottom,
  };
}

export type Profile = { scan: Scan; direction: 1 | -1; noseX: number; noseY: number };

export function rowAt(scan: Scan, y: number) {
  const index = Math.round(y * scan.height);
  const rows = scan.rows.slice(Math.max(0, index - 2), Math.min(scan.height, index + 3));
  const valid = rows.filter((row): row is Bounds => !!row);
  if (!valid.length) return undefined;
  return {
    left: valid.reduce((sum, row) => sum + row.left, 0) / valid.length,
    right: valid.reduce((sum, row) => sum + row.right, 0) / valid.length,
  };
}

export function profileFrom(scan: Scan): Profile {
  const height = scan.bottom - scan.top;
  const { landmarks } = scan;
  const eyeWidth = landmarks ? Math.abs(landmarks[263].x - landmarks[33].x) : 0;
  const faceWidth = landmarks ? Math.abs(landmarks[454].x - landmarks[234].x) : 1;
  if (landmarks && eyeWidth / Math.max(.01, faceWidth) > .48) {
    const noseFraction = (landmarks[1].x - Math.min(landmarks[454].x, landmarks[234].x)) / Math.max(.01, faceWidth);
    if (noseFraction > .28 && noseFraction < .72) throw new Error('Una foto di profilo è troppo frontale. Inquadra un solo lato del viso, con l’orecchio visibile.');
  }

  let best: { score: number; direction: 1 | -1; y: number; x: number } | undefined;
  for (const direction of [1, -1] as const) {
    const edge = (y: number) => {
      const row = rowAt(scan, y);
      return row ? direction === 1 ? row.right : -row.left : undefined;
    };
    for (let i = Math.round((scan.top + .33 * height) * scan.height); i < (scan.top + .64 * height) * scan.height; i++) {
      const y = i / scan.height;
      const x = edge(y);
      const before = edge(y - height * .105);
      const after = edge(y + height * .077);
      if (x === undefined || before === undefined || after === undefined) continue;
      const noseBump = x - (before * .53 + after * .47);
      const score = noseBump + .24 * Math.min(x - before, x - after) - .19 * Math.abs((y - scan.top) / height - .49);
      if (!best || score > best.score) best = { score, direction, y, x: x * direction };
    }
  }
  if (!best || best.score < .012) {
    throw new Error('Il contorno di un profilo è poco leggibile. Usa uno sfondo uniforme e inquadra tutta la testa.');
  }
  if (landmarks) {
    const nose = landmarks[1];
    const row = rowAt(scan, nose.y);
    const x = best.direction === 1 ? row?.right : row?.left;
    if (x !== undefined && Math.abs(nose.x - x) < .065 && Math.abs(nose.y - best.y) < height * .12) {
      return { scan, direction: best.direction, noseX: mix(nose.x, x, .65), noseY: nose.y };
    }
  }
  return { scan, direction: best.direction, noseX: best.x, noseY: best.y };
}

const nextPaint = () => new Promise<void>(resolve => setTimeout(resolve, 35));

export async function analyze(photos: Photos, progress: (message: string) => void) {
  progress('Caricamento dei modelli');
  const { face, segmenter, topology } = await getModels();
  const scans: Partial<Record<Angle, Scan>> = {};
  for (const angle of angles) {
    progress(`Analisi · ${angleNames[angle]}`);
    const canvas = await decode(photos[angle], angle);
    const exif = geometryV2() ? readExif(await photos[angle].arrayBuffer().catch(() => new ArrayBuffer(0))) : undefined;
    await nextPaint();
    const faces = face.detect(canvas).faceLandmarks;
    if (faces.length > 1) throw new Error(`${angleNames[angle]}. Inquadra una sola persona.`);
    const landmarks = faces[0];
    if (angle === 'front') {
      if (!landmarks) throw new Error('Volto non rilevato nella foto frontale. Usa luce uniforme e guarda l’obiettivo.');
      const width = landmarks[454].x - landmarks[234].x;
      const center = (landmarks[454].x + landmarks[234].x) / 2;
      // The benchmark hook (?bench) accepts smaller faces: the synthetic studio rig (50 mm at 1.6 m) gives 14.9%.
      if (width < (benchEnabled() ? .1 : .15) || Math.abs(landmarks[1].x - center) > width * .17) {
        throw new Error('Il volto nella foto frontale deve essere al centro e rivolto verso l’obiettivo.');
      }
    }
    segmenter.segment(canvas, result => {
      const mask = result.categoryMask;
      if (!mask) throw new Error('Impossibile leggere il contorno della testa.');
      scans[angle] = scan(canvas, mask.getAsUint8Array().slice(), mask.width, mask.height, landmarks);
    });
    const current = scans[angle]!;
    if (exif) current.exif = exif;
    if (current.top < 0 || current.top < .018 || current.bottom - current.top < .28) {
      throw new Error(`${angleNames[angle]}. Lascia un po’ di spazio sopra la testa e includi il mento.`);
    }
  }
  const a = profileFrom(scans.right!);
  const b = profileFrom(scans.left!);
  if (a.direction === b.direction) throw new Error('Carica due profili opposti. Il naso deve puntare a destra in una foto e a sinistra nell’altra.');
  progress('Composizione della testa e del taglio');
  await nextPaint();
  return { front: scans.front!, right: a.direction === 1 ? a : b, left: a.direction === 1 ? b : a, topology };
}

// Geometry v2 only: the same analysis on masks reduced to the head component (extra segmenter blobs removed), and the
// profile assignment (right = nose towards the image right) and nose position recomputed on those masks.
export function cleanForGeometry(inputs: Awaited<ReturnType<typeof analyze>>) {
  const clean = (source: Scan): Scan => {
    const { mask } = keepHeadComponent(source.mask, source.width, source.height);
    const next = scan(source.canvas, mask, source.width, source.height, source.landmarks);
    next.exif = source.exif;
    return next;
  };
  const front = clean(inputs.front);
  const profiles = [inputs.right, inputs.left].map((profile): Profile => {
    const cleaned = clean(profile.scan);
    try {
      return profileFrom(cleaned);
    } catch {
      return { ...profile, scan: cleaned };
    }
  });
  const right = profiles.find(profile => profile.direction === 1);
  const left = profiles.find(profile => profile.direction === -1);
  return { ...inputs, front, right: right && left ? right : profiles[0], left: right && left ? left : profiles[1] };
}
