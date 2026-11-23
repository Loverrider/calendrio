import { hairPreset, type HairProfile } from './hairProfile';
import type { Scalp } from './head';

export const scalpGrid = { across: 64, down: 72, u: 1.50, v: 1.88 };
export const strandPoints = 15;
export const strandsPerRow = 128;

export type GroomSurface = {
  scalp: Scalp;
  radii: Float32Array;
  guideRadii: Float32Array;
  hairline: Float32Array;
};
export type GroomData = { count: number; knots: Float32Array; height: number };

const clamp = (x: number, a = 0, b = 1) => Math.max(a, Math.min(x, b));
const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
const smooth = (a: number, b: number, x: number) => {
  const t = clamp((x - a) / (b - a));
  return t * t * (3 - 2 * t);
};
const clearScalp = (radius: number, surfaceRadius: number, blend: number) => {
  const deficit = surfaceRadius - radius;
  return radius + blend * .5 * (deficit + Math.hypot(deficit, .012));
};

export function scalpAxis(u: number, v: number): [number, number, number] {
  return [Math.sin(u), Math.cos(u) * Math.cos(v), Math.cos(u) * Math.sin(v)];
}

function scalpRadius(r: Float32Array, u: number, v: number) {
  const { across, down, u: uMax, v: vMax } = scalpGrid;
  const x = clamp((u / uMax + 1) * .5) * across;
  const y = clamp((v / vMax + 1) * .5) * down;
  const i = Math.min(Math.floor(x), across - 1);
  const j = Math.min(Math.floor(y), down - 1);
  const k = j * (across + 1) + i;
  return lerp(lerp(r[k], r[k + 1], x - i), lerp(r[k + across + 1], r[k + across + 2], x - i), y - j);
}

export function priorHairline(u: number) {
  const x = Math.abs(u);
  return .97 - .18 * smooth(.13, .78, x) + .12 * smooth(.74, 1.32, x);
}

function frontLimit(surface: GroomSurface, u: number) {
  const x = clamp((u / scalpGrid.u + 1) * .5) * scalpGrid.across;
  const i = Math.min(scalpGrid.across - 1, Math.floor(x));
  return lerp(surface.hairline[i], surface.hairline[i + 1], x - i);
}

const tau = Math.PI * 2;
const wave = (x: number, y: number) => Math.sin(x * 8.1 + y * 4.9) * .55
  + Math.sin(x * 16.3 - y * 10.7) * .30 + Math.sin(x * 32.9 + y * 19.1) * .15;

export function allocateGroom(count: number): GroomData {
  const height = Math.ceil(count / strandsPerRow);
  return { count, height, knots: new Float32Array(strandPoints * strandsPerRow * height * 4) };
}

export function fillGroom(surface: GroomSurface, profile: HairProfile, groom: GroomData, start: number, end: number) {
  const preset = hairPreset(profile);
  const { scalp, radii, guideRadii } = surface;
  const curly = smooth(.85, 2.1, preset.turns);
  for (let id = start; id < end; id++) {
    // An independent stream per follicle keeps the preview an exact subset of the final groom.
    let state = Math.imul(id + 1, 0x9e3779b9) >>> 0;
    const random = () => {
      state ^= state << 13;
      state ^= state >>> 17;
      state ^= state << 5;
      return (state >>> 0) / 4294967296;
    };
    const side = random() < .5 ? -1 : 1;
    const region = random();
    const baby = region < .06;
    const transition = region >= .06 && region < .20;
    const short = region < .38;
    const crown = region >= .38 && region < .52;
    const back = random() < (short ? .53 : .50);
    const across = random();
    const along = random();
    const size = random();
    const layer = random();
    const fly = !short && random() < .015;
    const rearLimit = -1.68 + .18 * across;
    const rear = -1.39 + 1.08 * along;
    const part = -.016 + .014 * Math.sin(6.3 * along + .4) + .007 * Math.sin(17 * along) + .003 * Math.sin(43 * along);
    const gap = lerp(.001, .008, smooth(.4, .92, along)) * (.37 + .89 * size);
    let u = short
      ? side * (back ? lerp(0, 1.47, across) : lerp(.50, 1.46, across))
      : side * (back ? .98 * across : gap + .92 * across ** 1.49) + part;
    if (baby && !back) u = side * (.005 + across * 1.30) + part;
    if (crown) u = side * (.002 + .31 * across ** 1.64) + part;
    if (transition) u = side * lerp(.80, 1.48, across ** .89);
    const front = frontLimit(surface, u);
    let v = back
      ? short ? lerp(rearLimit, -.31, along ** 1.08) : rear
      : lerp(-.57, front, along ** (short ? .97 : .83));
    if (baby && !back) v = front + .10 * (along ** 1.4 - .58);
    if (transition) v = lerp(-1.39, front - .09, along);
    if (crown) v = lerp(-.82, .55 + .18 * size, along);
    v += .028 * wave(u * 1.6, v) + (baby ? .033 : .019) * (size - .5);

    const forehead = smooth(.22, .83, v);
    const nape = 1 - smooth(-1.39, -.42, v);
    const temple = smooth(.37, 1.30, Math.abs(u));
    const clump = wave(u * 1.36 + .15 * side, v * 1.18);
    const phase = random() * tau;
    const bendPhase = wave(u, v) * 2.1 + side * .30 + (random() - .5) * 1.14;
    const variation = .66 + size * .50 + .24 * clump;
    const shortLength = (baby ? .009 + size * .047
      : lerp(.031, .22, (1 - .68 * nape) * (1 - .66 * temple))) * variation;
    const sweep = short ? shortLength * (.31 + .38 * (1 - nape))
      : (.36 + .27 * forehead) * variation * preset.spread * (1 - .64 * temple);
    const descent = short ? shortLength * (.59 + .22 * nape)
      : (.25 + .48 * nape) * variation * smooth(-1.75, -1.04, v);
    const partLoft = lerp(.57, 1, Math.max(forehead * .68, smooth(.015, .28, Math.abs(u - part))));
    const loft = short ? .003 + shortLength * .16 * layer
      : (.061 + .119 * forehead - .028 * nape) * preset.volume * (.24 + layer * .92) * variation * (1 - .87 * temple);
    const waviness = (short ? .045 : crown ? .69 : 1) * preset.wave * (.54 + .64 * random());
    const diameter = (.00039 + .00055 * random() ** .82) * preset.fibre * (baby ? .59 : transition ? 1.12 : 1);
    const liftOut = fly ? .014 + .042 * random() : 0;
    const rearFlow = 1 - smooth(-.72, -.16, v);
    const crownTwist = .14 * Math.sin(4.8 * v + 3.2 * u) - .17 * u;
    const toSide = crown ? side * (.058 + .16 * across) + crownTwist * 1.18
      : lerp(side * sweep, crownTwist * (short ? .32 : variation), rearFlow);
    const toRear = (short ? -descent * (transition ? 1.35 : 1)
      : crown ? .18 - .52 * rearFlow : lerp(.071 + .26 * forehead, -descent, rearFlow))
      * (1 - .32 * forehead * temple);
    const rootSurface = scalpRadius(radii, u, v);
    const rootOffset = rootSurface - scalpRadius(guideRadii, u, v);
    const localLoft = crown ? (.021 + .052 * layer) * preset.volume : loft * partLoft;
    const rootIndex = id * strandPoints * 4;

    for (let knot = 0; knot < strandPoints; knot++) {
      const t = knot / (strandPoints - 1);
      const fall = t ** (1.16 + size * .18);
      const arch = Math.sin(Math.PI * t ** 1.16) ** 1.12;
      const separate = smooth(.03, .46, t);
      const curl = tau * t * (short ? .54 : preset.turns * (.88 + .25 * size)) + bendPhase;
      const waveX = (preset.type === '4B' ? Math.asin(Math.sin(curl)) * .637 : Math.sin(curl)) * waviness;
      const waveUp = Math.cos(curl) * waviness * (.32 + .68 * curly);
      const wander = (short ? .0018 : .014 + liftOut * .36) * Math.sin(phase + 6 * t);
      const cu = clamp(u + toSide * fall * (1 - .28 * curly) + (waveX + wander) * separate, -1.49, 1.49);
      const cv = clamp(v + toRear * fall + (waveUp * .54 + wander * .43) * separate, -1.87, 1.87);
      const [x, y, z] = scalpAxis(cu, cv);
      const guided = scalpRadius(guideRadii, cu, cv) + rootOffset * (1 - smooth(0, .52, t));
      const emergence = smooth(0, .20, t);
      const radial = short && knot > 0
        ? clearScalp(guided, scalpRadius(radii, cu, cv), emergence)
        : guided;
      const lift = -0.0016 + localLoft * arch * (1 + .06 * side * forehead)
        + (liftOut + .003) * separate
        + (waveUp * .54 + wave(cu * 2, cv) * .007) * arch * (short ? .17 : 1);
      const clearance = Math.max(.001, lift);
      const offset = knot === 0 ? lift : clearance + (short ? .0025 : .0045) * separate;
      const drop = (short ? 0 : (.020 + .067 * forehead) * variation) * fall * fall * preset.fall * (1 - .46 * curly);
      const baseY = scalp.y + y * (scalp.ry * radial + offset);
      const py = baseY - drop;
      const dz = z * (scalp.rz * radial + offset) + (short ? 0 : .048 * forehead * arch + .014 * forehead * separate);
      const px = x * (scalp.rx * radial + offset);

      // Check longer curves after gravity and forward sweep have moved them off the sampled guide.
      const qy = (py - scalp.y) / scalp.ry;
      const qx = px / scalp.rx;
      const qz = dz / scalp.rz;
      const length = Math.hypot(qx, qy, qz);
      let push = 1;
      if (!short && knot > 0) {
        const skin = scalpRadius(radii, Math.asin(clamp(qx / length, -1, 1)), Math.atan2(qz, qy));
        push = clearScalp(length, skin + .003, emergence) / length;
      }
      const i = rootIndex + knot * 4;
      groom.knots[i] = scalp.x + px * push;
      groom.knots[i + 1] = scalp.y + qy * push * scalp.ry;
      groom.knots[i + 2] = scalp.z + dz * push;
      groom.knots[i + 3] = diameter * .5 * (1 - .80 * smooth(.68, 1, t));
    }
  }
}
