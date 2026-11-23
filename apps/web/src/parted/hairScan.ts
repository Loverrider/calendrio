import type { Fibre, HairType } from './hairProfile';

type Image = Pick<ImageData, 'data' | 'width' | 'height'>;
type Point = { x: number; y: number };
const neighbours = [[0, -1], [1, -1], [1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0], [-1, -1]] as const;
const median = (values: number[]) => values.sort((a, b) => a - b)[Math.floor(values.length / 2)];

export function photoIssue(file: File) {
  if (!/\.(jpe?g|png|webp)$/i.test(file.name) && !/^image\/(jpeg|png|webp)$/.test(file.type)) {
    return 'Scegli un file JPG, PNG o WebP.';
  }
  if (!file.size || file.size > 20 * 1024 * 1024) return 'Scegli una foto leggibile fino a 20 MB.';
  return '';
}

export async function readHairPhoto(file: File, limit: number) {
  const problem = photoIssue(file);
  if (problem) throw new Error(problem);
  const image = await createImageBitmap(file, { imageOrientation: 'from-image' }).catch(() => {
    throw new Error('La foto non si apre. Prova un file JPG, PNG o WebP.');
  });
  try {
    if (Math.min(image.width, image.height) < 150) throw new Error('Avvicina la fotocamera e usa una foto più nitida.');
    const factor = Math.min(1, limit / Math.max(image.width, image.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(image.width * factor);
    canvas.height = Math.round(image.height * factor);
    const context = canvas.getContext('2d', { willReadFrequently: true })!;
    context.fillStyle = '#fff';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    return context.getImageData(0, 0, canvas.width, canvas.height);
  } finally {
    image.close();
  }
}

function isolate({ width, height, data }: Image) {
  const border: number[] = [];
  const m = Math.max(2, Math.floor(Math.min(width, height) * .035));
  for (let i = 1; i < 32; i++) {
    const x = Math.round(i * (width - 1) / 32);
    const y = Math.round(i * (height - 1) / 32);
    border.push(y * width + m, y * width + width - m - 1, m * width + x, (height - 1 - m) * width + x);
  }
  const background = [0, 1, 2].map(channel => median(border.map(index => data[index * 4 + channel])));
  const contrast = (i: number) => Math.hypot(
    (data[i * 4] - background[0]) * .7,
    (data[i * 4 + 1] - background[1]) * .85,
    (data[i * 4 + 2] - background[2]) * .55,
  );
  const noise = border.map(contrast).sort((a, b) => a - b)[Math.floor(border.length * .88)];
  if (noise > 42) throw new Error('Lo sfondo varia troppo. Inquadra il capello su una superficie opaca e uniforme.');
  const threshold = Math.max(29, noise * 2.1 + 10);
  const mask = Uint8Array.from({ length: width * height }, (_, i) => Number(contrast(i) > threshold));
  const queue = new Int32Array(mask.length);
  let component = new Int32Array(0);
  let rejected = 0;
  for (let start = 0; start < mask.length; start++) {
    if (!mask[start]) continue;
    mask[start] = 0;
    queue[0] = start;
    let size = 1;
    for (let cursor = 0; cursor < size; cursor++) {
      const p = queue[cursor];
      const x = p % width;
      const y = Math.floor(p / width);
      for (const [dx, dy] of neighbours) {
        const nx = x + dx;
        const ny = y + dy;
        if (nx < 0 || ny < 0 || nx >= width || ny >= height) continue;
        const n = ny * width + nx;
        if (!mask[n]) continue;
        mask[n] = 0;
        queue[size++] = n;
      }
    }
    if (size > component.length) {
      if (component.length > 24) rejected += component.length;
      component = queue.slice(0, size);
    } else if (size > 24) rejected += size;
  }
  if (component.length < 32 || component.length > mask.length * .23 || rejected > component.length * .37) {
    throw new Error('Non riesco a isolare una ciocca. Usa un solo campione ben separato dallo sfondo.');
  }
  let x0 = width;
  let y0 = height;
  let x1 = 0;
  let y1 = 0;
  for (const i of component) {
    const x = i % width;
    const y = Math.floor(i / width);
    x0 = Math.min(x0, x); x1 = Math.max(x1, x);
    y0 = Math.min(y0, y); y1 = Math.max(y1, y);
  }
  if (Math.max(x1 - x0, y1 - y0) < Math.max(width, height) * .22
    || x0 < 2 || y0 < 2 || x1 > width - 3 || y1 > height - 3) {
    throw new Error('Inquadra il campione intero più da vicino, con un piccolo bordo libero.');
  }
  const w = x1 - x0 + 5;
  const h = y1 - y0 + 5;
  const cropped = new Uint8Array(w * h);
  for (const i of component) {
    cropped[(Math.floor(i / width) - y0 + 2) * w + i % width - x0 + 2] = 1;
  }
  return { mask: cropped, w, h, area: component.length };
}

function skeleton(mask: Uint8Array, width: number) {
  const offsets = neighbours.map(([x, y]) => y * width + x);
  let candidates = Array.from(mask.keys()).filter(i => mask[i]);
  const drop: number[] = [];
  for (let pass = 0; pass < 128; pass++) {
    let changed = false;
    for (let stage = 0; stage < 2; stage++) {
      for (const index of candidates) {
        const a = offsets.map(offset => mask[index + offset]);
        const count = a.reduce((sum, value) => sum + value, 0);
        if (count < 2 || count > 6) continue;
        let transitions = 0;
        for (let j = 0; j < 8; j++) if (!a[j] && a[(j + 1) % 8]) transitions++;
        if (transitions !== 1) continue;
        const blocked = stage ? a[0] * a[2] * a[6] || a[0] * a[4] * a[6] : a[0] * a[2] * a[4] || a[2] * a[4] * a[6];
        if (!blocked) drop.push(index);
      }
      for (const index of drop) mask[index] = 0;
      if (drop.length) {
        changed = true;
        candidates = candidates.filter(index => mask[index]);
        drop.length = 0;
      }
    }
    if (!changed) break;
  }
  return candidates;
}

function trace(image: Image) {
  const { mask, w, h, area } = isolate(image);
  const candidates = skeleton(mask, w);
  if (!candidates.length) throw new Error('Forma della ciocca non leggibile.');
  const offsets = neighbours.map(([x, y]) => y * w + x);
  const parents = new Int32Array(mask.length);
  const queue = new Int32Array(candidates.length);
  function sweep(start: number) {
    parents.fill(-1);
    parents[start] = start;
    queue[0] = start;
    let count = 1;
    for (let i = 0; i < count; i++) {
      const point = queue[i];
      for (const offset of offsets) {
        const next = point + offset;
        if (!mask[next] || parents[next] >= 0) continue;
        parents[next] = point;
        queue[count++] = next;
      }
    }
    return queue[count - 1];
  }
  const first = sweep(candidates[0]);
  const last = sweep(first);
  const points: Point[] = [];
  for (let i = last; i !== first; i = parents[i]) points.push({ x: i % w, y: Math.floor(i / w) });
  points.push({ x: first % w, y: Math.floor(first / w) });
  const distances = points.map(() => 0);
  for (let i = 1; i < points.length; i++) {
    distances[i] = distances[i - 1] + Math.hypot(points[i].x - points[i - 1].x, points[i].y - points[i - 1].y);
  }
  const length = distances[distances.length - 1];
  if (length < 48 || points.length < candidates.length * .57) {
    throw new Error('Il campione ha troppi incroci o è troppo corto. Riprova con una ciocca distesa senza tirarla.');
  }
  if (area / length > Math.max(w, h) * .12) {
    throw new Error('La ciocca è troppo larga o sovrapposta. Separa un piccolo gruppo di capelli senza stirarlo.');
  }
  const curve: Point[] = [];
  const samples = Math.min(110, Math.max(24, Math.ceil(length / 4)));
  let index = 1;
  for (let i = 0; i <= samples; i++) {
    const position = length * i / samples;
    while (index < distances.length - 1 && distances[index] < position) index++;
    const a = points[index - 1];
    const b = points[index];
    const t = (position - distances[index - 1]) / (distances[index] - distances[index - 1]);
    curve.push({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t });
  }
  return { curve, area, span: Math.max(w, h) - 4 };
}

const angleDelta = (a: number, b: number) => Math.atan2(Math.sin(b - a), Math.cos(b - a));

export function classifyHair(image: Image): { type: HairType; ambiguous: HairType | null } {
  const { curve, span } = trace(image);
  const length = curve.slice(1).reduce((sum, p, i) => sum + Math.hypot(p.x - curve[i].x, p.y - curve[i].y), 0);
  const directions = curve.slice(4).map((p, i) => Math.atan2(p.y - curve[i].y, p.x - curve[i].x));
  const turns = directions.slice(1).map((a, i) => angleDelta(directions[i], a));
  const winding = Math.abs(turns.reduce((sum, value) => sum + value, 0));
  const bend = turns.reduce((sum, value) => sum + Math.max(0, Math.abs(value) - .028), 0);
  const ratio = length / span;
  if (bend < .85 && ratio < 1.075) return { type: bend < .27 ? '1A' : '1B', ambiguous: '1C' };
  if (bend < 2.5 && ratio < 1.10) return { type: '1C', ambiguous: '2A' };
  if (winding < 4.25 && ratio < 1.74 && bend < 19) {
    if (ratio < 1.18) return { type: '2A', ambiguous: '2B' };
    if (ratio < 1.37) return { type: '2B', ambiguous: ratio > 1.30 ? '2C' : null };
    return { type: '2C', ambiguous: '3A' };
  }
  const compactness = Math.max(ratio, 1 + bend / 17);
  if (compactness < 1.95) return { type: '3A', ambiguous: '2C' };
  if (compactness < 2.25) return { type: '3B', ambiguous: null };
  if (compactness < 2.75) return { type: '3C', ambiguous: '4A' };
  if (compactness < 3.30) return { type: '4A', ambiguous: '3C' };
  if (compactness < 4.15 || winding < bend * .38) return { type: '4B', ambiguous: '4C' };
  return { type: '4C', ambiguous: '4B' };
}

export function measureFibre(image: Image, fieldMm: number): { microns: number; fibre: Fibre | null } {
  if (!Number.isFinite(fieldMm) || fieldMm <= 0 || fieldMm > 300) {
    throw new Error('Inserisci la larghezza reale dell’inquadratura in millimetri.');
  }
  const { curve, area } = trace(image);
  const length = curve.slice(1).reduce((sum, p, i) => sum + Math.hypot(p.x - curve[i].x, p.y - curve[i].y), 0);
  const pixels = area / length;
  if (pixels < 5) throw new Error('Il fusto occupa meno di 5 pixel. Serve una macro più ravvicinata.');
  const pitch = fieldMm * 1000 / image.width;
  const microns = pixels * pitch;
  if (microns < 20 || microns > 180) {
    throw new Error('La scala non corrisponde a un singolo capello. Controlla i millimetri e scatta di nuovo.');
  }
  // Display bands for the try-on, with a two-edge-pixel uncertainty margin.
  const uncertainty = pitch * 2;
  const fibre = microns + uncertainty < 55 ? 'fine'
    : microns - uncertainty > 85 ? 'spessa'
      : microns - uncertainty >= 55 && microns + uncertainty <= 85 ? 'media' : null;
  return { microns: Math.round(microns), fibre };
}
