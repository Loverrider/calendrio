// Joint multi-view head fit (pure: no three.js scene, no DOM).
//
// Unknowns (Levenberg-Marquardt, dense normal equations, forward-difference Jacobian):
//  - per view: camera pose relative to the head frame (rotation vector increment + translation) and log focal
//    length (soft prior from the intrinsics status, hard bounds at +-2 sigma);
//  - skull: ellipsoid centred on the symmetry plane x = 0 (cy, cz, semi-axes a, b, c). Its posterior half is the
//    back profile of the head (see skullRearZ);
//  - face shape: offsets of M control landmarks (farthest-point sample of the canonical landmarks, default 80);
//    the 468 landmarks follow as base + sum of w_ij * offset_j (4 nearest controls, Gaussian weights).
//    Deviation from "468 free offsets": a dense solve of 1404 unknowns does not fit the time budget; the
//    interpolated field is smooth by construction and is further regularised with a graph Laplacian and a ridge
//    on the landmark offsets (which also fixes the gauge between head pose and shape, see below).
// Residuals: perspective reprojection of the landmarks that each view provides (weights allow the profile views
// to give only their visible, confident side); signed distance of the projected skull contour from the photo mask
// (contour samples inside the projected landmark hull are ignored: there the mask edge belongs to the face);
// Laplacian + ridge on the offsets; focal and skull priors. Huber loss on landmarks and silhouette.
//
// Units: the units of `canonical` (centimetres for the MediaPipe model). Head frame = frame of `canonical`
// (+Y up, the face looks towards +Z).
import {
  add3, cross3, dot3, mul3, normalize3, norm3, poseFromYawPitch, project, rotationFromVector, scale3, sub3,
  type Intrinsics, type Mat3, type Pose, type Vec2, type Vec3,
} from './camera';
import { levenbergMarquardt } from './lm';
import { solvePnP } from './pnp';

// MediaPipe landmark indices used for sizing the skull.
const LM = { forehead: 10, chin: 152, cheekRight: 234, cheekLeft: 454 } as const;

// ---------- distance transform ----------

const BIG = 1e12;

// Felzenszwalb & Huttenlocher exact squared Euclidean distance transform of a 1D function.
function squaredDistance1D(f: Float64Array, n: number, out: Float64Array, v: Int32Array, z: Float64Array) {
  let k = 0;
  v[0] = 0; z[0] = -Infinity; z[1] = Infinity;
  for (let q = 1; q < n; q++) {
    let s = ((f[q] + q * q) - (f[v[k]] + v[k] * v[k])) / (2 * q - 2 * v[k]);
    while (s <= z[k]) {
      k--;
      s = ((f[q] + q * q) - (f[v[k]] + v[k] * v[k])) / (2 * q - 2 * v[k]);
    }
    k++;
    v[k] = q; z[k] = s; z[k + 1] = Infinity;
  }
  k = 0;
  for (let q = 0; q < n; q++) {
    while (z[k + 1] < q) k++;
    out[q] = (q - v[k]) * (q - v[k]) + f[v[k]];
  }
}

// Euclidean distance (pixels) from every pixel to the nearest pixel where `feature` is 1. Pixels are
// points at their centres. If there is no feature pixel the distance is width + height.
export function distanceTransform(feature: Uint8Array, width: number, height: number): Float32Array {
  const size = Math.max(width, height);
  const f = new Float64Array(size), out = new Float64Array(size), v = new Int32Array(size), z = new Float64Array(size + 1);
  const grid = new Float64Array(width * height);
  for (let i = 0; i < grid.length; i++) grid[i] = feature[i] ? 0 : BIG;
  for (let x = 0; x < width; x++) {
    for (let y = 0; y < height; y++) f[y] = grid[y * width + x];
    squaredDistance1D(f, height, out, v, z);
    for (let y = 0; y < height; y++) grid[y * width + x] = out[y];
  }
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) f[x] = grid[y * width + x];
    squaredDistance1D(f, width, out, v, z);
    for (let x = 0; x < width; x++) grid[y * width + x] = out[x];
  }
  const result = new Float32Array(width * height);
  for (let i = 0; i < result.length; i++) result[i] = grid[i] >= BIG / 2 ? width + height : Math.sqrt(grid[i]);
  return result;
}

export type SignedDistanceField = {
  data: Float32Array; width: number; height: number;
  // 1 where the nearest silhouette boundary pixel touches skin (a skin-vs-background edge), 0 where it touches hair.
  // Absent: every boundary is treated as skin (two-sided residual).
  skin?: Uint8Array;
};

// Signed distance to the mask boundary: positive inside the mask, negative outside, zero on the pixel edge
// between a foreground and a background pixel (so the value is +-0.5 on the pixels next to the boundary).
export function signedDistanceField(mask: ArrayLike<number>, width: number, height: number, isForeground: (value: number) => boolean = value => value > 0,
  isSkin?: (value: number) => boolean): SignedDistanceField {
  const foreground = new Uint8Array(width * height), background = new Uint8Array(width * height);
  for (let i = 0; i < foreground.length; i++) {
    if (isForeground(mask[i])) foreground[i] = 1; else background[i] = 1;
  }
  const toBackground = distanceTransform(background, width, height);
  const toForeground = distanceTransform(foreground, width, height);
  const data = new Float32Array(width * height);
  for (let i = 0; i < data.length; i++) data[i] = foreground[i] ? toBackground[i] - .5 : -(toForeground[i] - .5);
  if (!isSkin) return { data, width, height };
  // Classify the boundary: a foreground pixel with a background 4-neighbour is a boundary pixel, skin or hair by its label.
  const skinEdge = new Uint8Array(width * height), hairEdge = new Uint8Array(width * height);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = y * width + x;
      if (!foreground[i]) continue;
      // Image borders are not silhouette edges.
      if (x === 0 || y === 0 || x === width - 1 || y === height - 1) continue;
      if (foreground[i - 1] && foreground[i + 1] && foreground[i - width] && foreground[i + width]) continue;
      (isSkin(mask[i]) ? skinEdge : hairEdge)[i] = 1;
    }
  }
  const toSkin = distanceTransform(skinEdge, width, height), toHair = distanceTransform(hairEdge, width, height);
  const skin = new Uint8Array(width * height);
  for (let i = 0; i < skin.length; i++) skin[i] = toSkin[i] <= toHair[i] ? 1 : 0;
  return { data, width, height, skin };
}

// Bilinear sample at pixel coordinates (u, v) of the field's own grid (pixel centres at +0.5), clamped at the border.
export function sampleField(field: SignedDistanceField, u: number, v: number): number {
  const { data, width, height } = field;
  const x = Math.min(Math.max(u - .5, 0), width - 1), y = Math.min(Math.max(v - .5, 0), height - 1);
  const x0 = Math.min(Math.floor(x), width - 2 >= 0 ? width - 2 : 0), y0 = Math.min(Math.floor(y), height - 2 >= 0 ? height - 2 : 0);
  const x1 = Math.min(x0 + 1, width - 1), y1 = Math.min(y0 + 1, height - 1);
  const fx = x - x0, fy = y - y0;
  const top = data[y0 * width + x0] * (1 - fx) + data[y0 * width + x1] * fx;
  const bottom = data[y1 * width + x0] * (1 - fx) + data[y1 * width + x1] * fx;
  return top * (1 - fy) + bottom * fy;
}

// Silhouette residual in the field's own pixels. The skull contour is never attracted to the observed silhouette: it is only
// penalised when it leaves it (d < 0). The silhouette is an upper bound of the skull, not a target: the hair volume lies outside
// the skull, and so do the facial surface (nose, lips, chin) and the neck, which show up as skin-against-background edges
// centimetres away from any skull boundary. A two-sided residual on those edges rewards turning the head (mostly in pitch)
// and the true pose stops being a minimum of the fit. A field without skin flags (plain masks) keeps the two-sided signed
// distance, for callers whose mask is the silhouette of the modelled surface itself.
export function silhouetteResidual(field: SignedDistanceField, u: number, v: number): number {
  const d = sampleField(field, u, v);
  return field.skin ? Math.min(d, 0) : d;
}

// ---------- skull ----------

// Ellipsoid centred at (0, cy, cz) with semi-axes a (x), b (y), c (z).
export type Skull = { cy: number; cz: number; a: number; b: number; c: number };

// z of the back of the skull at height y (undefined above or below the ellipsoid).
export function skullRearZ(skull: Skull, y: number): number | undefined {
  const t = (y - skull.cy) / skull.b;
  return Math.abs(t) >= 1 ? undefined : skull.cz - skull.c * Math.sqrt(1 - t * t);
}

// Starting skull from the (canonical or current) landmarks: width from the cheeks, vertex 28% of the
// forehead-chin height above the forehead point, floor at 30% of that height above the chin, depth 1.25 face widths.
export function initialSkull(landmarks: ArrayLike<Vec3>): Skull {
  const width = Math.abs(landmarks[LM.cheekLeft][0] - landmarks[LM.cheekRight][0]);
  const height = landmarks[LM.forehead][1] - landmarks[LM.chin][1];
  const top = landmarks[LM.forehead][1] + .28 * height, bottom = landmarks[LM.chin][1] + .30 * height;
  const c = .625 * width;
  const front = landmarks[LM.forehead][2] + .03 * width;
  return { cy: (top + bottom) / 2, cz: front - c, a: .535 * width, b: (top - bottom) / 2, c };
}

// Points of the occluding contour of the ellipsoid seen from `camera` (scene coordinates); undefined if the camera
// is inside it. The contour is the intersection of the ellipsoid with the polar plane of the camera.
export function skullContour(skull: Skull, camera: Vec3, count: number): Vec3[] | undefined {
  const { cy, cz, a, b, c } = skull;
  const q: Vec3 = [camera[0] / a, (camera[1] - cy) / b, (camera[2] - cz) / c];
  const q2 = dot3(q, q);
  if (q2 <= 1.0001) return undefined;
  const qhat = scale3(q, 1 / Math.sqrt(q2));
  let e1 = cross3(qhat, [0, 1, 0]);
  if (norm3(e1) < 1e-6) e1 = [1, 0, 0];
  e1 = normalize3(e1);
  const e2 = cross3(qhat, e1);
  const u0 = scale3(q, 1 / q2), rho = Math.sqrt(1 - 1 / q2);
  const points: Vec3[] = [];
  for (let k = 0; k < count; k++) {
    const phi = 2 * Math.PI * k / count, cp = Math.cos(phi) * rho, sp = Math.sin(phi) * rho;
    const u: Vec3 = [u0[0] + cp * e1[0] + sp * e2[0], u0[1] + cp * e1[1] + sp * e2[1], u0[2] + cp * e1[2] + sp * e2[2]];
    points.push([a * u[0], cy + b * u[1], cz + c * u[2]]);
  }
  return points;
}

// ---------- geometry helpers ----------

function convexHull(points: Vec2[]): Vec2[] {
  const sorted = [...points].sort((p, q) => p[0] - q[0] || p[1] - q[1]);
  if (sorted.length < 3) return sorted;
  const cross = (o: Vec2, p: Vec2, q: Vec2) => (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0]);
  const lower: Vec2[] = [];
  for (const p of sorted) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  const upper: Vec2[] = [];
  for (const p of [...sorted].reverse()) {
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
    upper.push(p);
  }
  return [...lower.slice(0, -1), ...upper.slice(0, -1)];
}

// Counter-clockwise convex polygon test with a margin in pixels (positive = shrink the polygon).
function insideHull(hull: Vec2[], u: number, v: number, margin: number): boolean {
  if (hull.length < 3) return false;
  for (let i = 0; i < hull.length; i++) {
    const p = hull[i], q = hull[(i + 1) % hull.length];
    const ex = q[0] - p[0], ey = q[1] - p[1];
    const length = Math.hypot(ex, ey) || 1;
    if ((ex * (v - p[1]) - ey * (u - p[0])) / length < margin) return false;
  }
  return true;
}

function farthestPointSample(points: ArrayLike<Vec3>, count: number, start: number): number[] {
  const chosen = [start];
  const nearest = new Float64Array(points.length).fill(Infinity);
  while (chosen.length < Math.min(count, points.length)) {
    const last = points[chosen[chosen.length - 1]];
    let best = -1, bestDistance = -1;
    for (let i = 0; i < points.length; i++) {
      nearest[i] = Math.min(nearest[i], norm3(sub3(points[i], last)));
      if (nearest[i] > bestDistance) { bestDistance = nearest[i]; best = i; }
    }
    chosen.push(best);
  }
  return chosen;
}

// The `count` candidates (indices into `points`) nearest to `target`, as slots of `candidates`.
function nearestSlots(points: ArrayLike<Vec3>, target: Vec3, candidates: readonly number[], count: number, skip = -1): Array<{ slot: number; distance: number }> {
  const list: Array<{ slot: number; distance: number }> = [];
  candidates.forEach((pointIndex, slot) => {
    if (pointIndex !== skip) list.push({ slot, distance: norm3(sub3(points[pointIndex], target)) });
  });
  list.sort((p, q) => p.distance - q.distance);
  return list.slice(0, count);
}

// ---------- fit ----------

export type FitView = {
  role: string;
  // Nominal camera azimuth in the bench convention (0 front, +90 right, -90 left); pitch defaults to 0.
  yawDeg: number;
  pitchDeg?: number;
  width: number;
  height: number;
  intrinsics: Intrinsics;
  // Pixel landmarks (up to 468 used). undefined entries are ignored.
  landmarks?: ArrayLike<Vec2 | undefined>;
  // 0..1 confidence per landmark (default 1 where the landmark exists). Use 0 for the hidden side of a profile.
  landmarkWeights?: ArrayLike<number>;
  // Signed distance of the photo mask (positive inside). May have a lower resolution than the photo.
  sdf?: SignedDistanceField;
  initialPose?: Pose;
  // Landmarks that must lie on the silhouette boundary of this view (the nose and chin line of a profile photo):
  // two-sided signed-distance residual, needs `sdf`.
  silhouetteLandmarks?: readonly number[];
  // Pixel position of the nose tip (landmark 1): centres the nominal initial pose of a view without landmarks.
  noseAnchor?: Vec2;
};

export type FitOptions = {
  views: FitView[];
  // Canonical landmark positions (468).
  canonical: ArrayLike<Vec3>;
  // Current best landmark estimate used as zero of the offsets (default: canonical).
  initialShape?: ArrayLike<Vec3>;
  initialSkull?: Skull;
  controlCount?: number;
  landmarkSigmaPx?: number;
  silhouetteSigmaPx?: number;
  silhouetteSamples?: number;
  // Regularisation scales, as fractions of the face width.
  laplacianSigma?: number;
  ridgeSigma?: number;
  // 1-sigma (degrees) of the soft prior on how far a view with landmarks may turn from its initial estimate (default 20; 8 for silhouette-only views).
  rotationPriorSigmaDeg?: number;
  // Same for the yaw of a view without landmarks (default 8).
  silhouetteRotationPriorSigmaDeg?: number;
  // 1-sigma (degrees) for the pitch and roll of a view without landmarks (default 2.5): a profile photo is taken level,
  // while its yaw is only nominal (measured: ground-truth yaw is 2-7 degrees off nominal, ground-truth pitch 0-3).
  silhouettePitchRollPriorSigmaDeg?: number;
  maxIterations?: number;
};

export type FitViewReport = {
  role: string;
  landmarkCount: number;
  landmarkRmsPx: number;
  silhouetteCount: number;
  silhouetteRmsPx: number;
  // Fitted focal length / initial focal length.
  focalRatio: number;
};

export type FitResult = {
  poses: Pose[];
  intrinsics: Intrinsics[];
  landmarks3D: Vec3[];
  skull: Skull;
  report: {
    views: FitViewReport[];
    iterations: number;
    converged: boolean;
    initialCost: number;
    cost: number;
    timeMs: number;
  };
};

const PER_VIEW = 7; // omega(3), t(3), log f

export function fitHead(options: FitOptions): FitResult {
  const started = performance.now();
  const { views, canonical } = options;
  const N = canonical.length;
  const V = views.length;
  const base: Vec3[] = Array.from({ length: N }, (_, i) => [...(options.initialShape ?? canonical)[i]] as Vec3);
  const faceW = Math.abs(base[LM.cheekLeft][0] - base[LM.cheekRight][0]);
  const faceH = base[LM.forehead][1] - base[LM.chin][1];
  const landmarkSigma = options.landmarkSigmaPx ?? 1.5;
  const silhouetteSigma = options.silhouetteSigmaPx ?? 3;
  const sampleCount = options.silhouetteSamples ?? 48;
  const laplacianSigma = (options.laplacianSigma ?? .05) * faceW;
  const ridgeSigma = (options.ridgeSigma ?? .1) * faceW;

  // Shape model: control landmarks, interpolation weights, control graph.
  const M = Math.min(options.controlCount ?? 80, N);
  const controls = farthestPointSample(base, M, 1 < N ? 1 : 0);
  const controlPoints = controls.map(i => base[i]);
  let spacing = 0;
  controls.forEach((c, j) => { spacing += nearestSlots(base, controlPoints[j], controls, 1, c)[0]?.distance ?? 0; });
  const bandwidth = Math.max(1e-6, spacing / M);
  const K = Math.min(4, M);
  const interpIndex = new Int32Array(N * K), interpWeight = new Float64Array(N * K);
  for (let i = 0; i < N; i++) {
    const near = nearestSlots(base, base[i], controls, K);
    let sum = 0;
    near.forEach((entry, k) => {
      const w = Math.exp(-entry.distance * entry.distance / (2 * bandwidth * bandwidth));
      interpIndex[i * K + k] = entry.slot; interpWeight[i * K + k] = w; sum += w;
    });
    if (sum < 1e-12) { interpWeight[i * K] = 1; sum = 1; }
    for (let k = 0; k < K; k++) interpWeight[i * K + k] /= sum;
  }
  const graphK = Math.min(5, M - 1);
  const graph: number[][] = controls.map((c, j) => nearestSlots(base, controlPoints[j], controls, graphK, c).map(entry => entry.slot));

  // Initial poses.
  const priorIntr = views.map(view => view.intrinsics);
  const landmarkAt = (view: FitView, i: number): Vec2 | undefined => {
    const p = view.landmarks?.[i];
    return p && Number.isFinite(p[0]) && Number.isFinite(p[1]) ? p : undefined;
  };
  const weightAt = (view: FitView, i: number) => landmarkAt(view, i) ? Math.max(0, view.landmarkWeights?.[i] ?? 1) : 0;
  const weightsOf = (view: FitView) => Array.from({ length: N }, (_, i) => weightAt(view, i));
  const centroid: Vec3 = [0, 0, 0];
  for (const p of base) for (let k = 0; k < 3; k++) centroid[k] += p[k] / N;

  const countOf = (view: FitView) => weightsOf(view).filter(w => w > 0).length;
  let reference = -1;
  views.forEach((view, i) => {
    if (countOf(view) >= 12 && (reference < 0 || Math.abs(view.yawDeg) < Math.abs(views[reference].yawDeg))) reference = i;
  });
  let referenceDistance: number, referenceFocal: number;
  const initialPoses: Pose[] = new Array(V);
  if (reference >= 0) {
    const view = views[reference];
    const solved = solvePnP(base, Array.from({ length: N }, (_, i) => landmarkAt(view, i) ?? [NaN, NaN] as Vec2), {
      intrinsics: view.intrinsics, weights: weightsOf(view), initial: view.initialPose,
    });
    if (solved) {
      initialPoses[reference] = solved.pose;
      referenceDistance = add3(mulVec(solved.pose.R, centroid), solved.pose.t)[2];
    } else {
      referenceDistance = view.intrinsics.fx * faceW / (.4 * view.width);
    }
    referenceFocal = view.intrinsics.fx;
  } else {
    referenceDistance = views[0].intrinsics.fx * faceW / (.4 * views[0].width);
    referenceFocal = views[0].intrinsics.fx;
  }
  views.forEach((view, i) => {
    if (initialPoses[i]) return;
    if (view.initialPose) { initialPoses[i] = view.initialPose; return; }
    const distance = referenceDistance * view.intrinsics.fx / referenceFocal;
    const nominal = poseFromYawPitch(view.yawDeg, view.pitchDeg ?? 0, distance, centroid);
    initialPoses[i] = nominal;
    if (view.noseAnchor && countOf(view) < 12) {
      // Shift the nominal pose sideways so that the nose tip projects on the anchor.
      const nose = base[1];
      const rotated = mulVec(nominal.R, nose);
      const z = rotated[2] + nominal.t[2];
      const t: Vec3 = [(view.noseAnchor[0] - view.intrinsics.cx) / view.intrinsics.fx * z - rotated[0],
        (view.noseAnchor[1] - view.intrinsics.cy) / view.intrinsics.fy * z - rotated[1], nominal.t[2]];
      initialPoses[i] = { R: nominal.R, t };
    }
    if (countOf(view) >= 12) {
      const solved = solvePnP(base, Array.from({ length: N }, (_, k) => landmarkAt(view, k) ?? [NaN, NaN] as Vec2), {
        intrinsics: view.intrinsics, weights: weightsOf(view), initial: nominal,
      });
      if (solved && solved.rmsPx < .15 * view.width) initialPoses[i] = solved.pose;
    }
  });
  const R0: Mat3[] = initialPoses.map(p => p.R);
  // A view with landmarks is free to turn (prior 20 degrees); a silhouette-only view stays near its nominal pose: 8 degrees of
  // yaw and 2.5 of pitch and roll. The rotation increment is applied in the camera frame (R = exp(omega) R0, camera x right, y down,
  // z forward), so omega_x is the pitch of the view, omega_y its yaw and omega_z its roll (checked empirically in
  // fitHead.test.ts 'rotation increment axes': a 5 degree omega_y changes the bench yaw by about 5 degrees and not the pitch, omega_x
  // changes the pitch only, omega_z the roll only).
  const rotationSigmas = views.map(view => {
    const deg = Math.PI / 180;
    if (countOf(view) >= 12) { const sigma = (options.rotationPriorSigmaDeg ?? 20) * deg; return [sigma, sigma, sigma]; }
    const pitchRoll = (options.silhouettePitchRollPriorSigmaDeg ?? 2.5) * deg;
    return [pitchRoll, (options.silhouetteRotationPriorSigmaDeg ?? 8) * deg, pitchRoll];
  });

  // Skull.
  const skull0 = options.initialSkull ?? initialSkull(base);
  const skullOffset = PER_VIEW * V;
  const shapeOffset = skullOffset + 5;
  const n = shapeOffset + 3 * M;

  // Per-view landmark data.
  type ViewData = { index: number[]; obs: number[]; scale: number[]; sdf?: SignedDistanceField; sdfScale: number; anchors: number[] };
  const data: ViewData[] = views.map(view => {
    const index: number[] = [], obs: number[] = [], scale: number[] = [];
    for (let i = 0; i < N; i++) {
      const w = weightAt(view, i);
      if (w <= 0) continue;
      const p = landmarkAt(view, i)!;
      index.push(i); obs.push(p[0], p[1]); scale.push(Math.sqrt(w) / landmarkSigma);
    }
    return { index, obs, scale, sdf: view.sdf, sdfScale: view.sdf ? view.sdf.width / view.width : 1, anchors: view.sdf ? [...(view.silhouetteLandmarks ?? [])] : [] };
  });
  const gates: Uint8Array[] = views.map(() => new Uint8Array(sampleCount));

  // Residual layout.
  const rowsLandmarks = data.map(d => d.index.length * 2);
  const rowsSilhouette = data.map(d => d.sdf ? sampleCount : 0);
  const rowsAnchors = data.map(d => d.anchors.length);
  const total = rowsLandmarks.reduce((s, v) => s + v, 0) + rowsSilhouette.reduce((s, v) => s + v, 0) + rowsAnchors.reduce((s, v) => s + v, 0) + 3 * M + 3 * N + 6 + 3 * M + V + 3 * V + 5;
  const huber = new Float64Array(total);
  {
    let p = 0;
    for (let v = 0; v < V; v++) {
      huber.fill(2.5, p, p + rowsLandmarks[v]); p += rowsLandmarks[v];
      huber.fill(2, p, p + rowsSilhouette[v]); p += rowsSilhouette[v];
      huber.fill(2, p, p + rowsAnchors[v]); p += rowsAnchors[v];
    }
  }
  const focal0 = priorIntr.map(intr => Math.log(intr.fx));

  const unpackPose = (x: ArrayLike<number>, v: number): Pose => ({
    R: mul3(rotationFromVector([x[PER_VIEW * v], x[PER_VIEW * v + 1], x[PER_VIEW * v + 2]]), R0[v]),
    t: [initialPoses[v].t[0] + x[PER_VIEW * v + 3], initialPoses[v].t[1] + x[PER_VIEW * v + 4], initialPoses[v].t[2] + x[PER_VIEW * v + 5]],
  });
  const unpackIntrinsics = (x: ArrayLike<number>, v: number): Intrinsics => {
    const f = Math.exp(x[PER_VIEW * v + 6]);
    return { ...priorIntr[v], fx: f, fy: f };
  };
  const unpackSkull = (x: ArrayLike<number>): Skull => ({ cy: x[skullOffset], cz: x[skullOffset + 1], a: x[skullOffset + 2], b: x[skullOffset + 3], c: x[skullOffset + 4] });
  const shapeAt = (x: ArrayLike<number>): Vec3[] => base.map((p, i) => {
    let dx = 0, dy = 0, dz = 0;
    for (let k = 0; k < K; k++) {
      const w = interpWeight[i * K + k], o = shapeOffset + 3 * interpIndex[i * K + k];
      dx += w * x[o]; dy += w * x[o + 1]; dz += w * x[o + 2];
    }
    return [p[0] + dx, p[1] + dy, p[2] + dz];
  });
  const cameraOf = (pose: Pose): Vec3 => scale3([
    pose.R[0] * pose.t[0] + pose.R[3] * pose.t[1] + pose.R[6] * pose.t[2],
    pose.R[1] * pose.t[0] + pose.R[4] * pose.t[1] + pose.R[7] * pose.t[2],
    pose.R[2] * pose.t[0] + pose.R[5] * pose.t[1] + pose.R[8] * pose.t[2],
  ], -1);

  const residuals = (x: Float64Array): Float64Array => {
    const out = new Float64Array(total);
    let p = 0;
    const shape = shapeAt(x);
    const skull = unpackSkull(x);
    for (let v = 0; v < V; v++) {
      const d = data[v];
      const pose = unpackPose(x, v), intr = unpackIntrinsics(x, v);
      const R = pose.R, t = pose.t;
      for (let k = 0; k < d.index.length; k++) {
        const X = shape[d.index[k]];
        const cx = R[0] * X[0] + R[1] * X[1] + R[2] * X[2] + t[0];
        const cy = R[3] * X[0] + R[4] * X[1] + R[5] * X[2] + t[1];
        const cz = R[6] * X[0] + R[7] * X[1] + R[8] * X[2] + t[2];
        if (cz <= 1e-9) { out[p++] = 1e3; out[p++] = 1e3; continue; }
        out[p++] = (intr.fx * cx / cz + intr.cx - d.obs[2 * k]) * d.scale[k];
        out[p++] = (intr.fy * cy / cz + intr.cy - d.obs[2 * k + 1]) * d.scale[k];
      }
      if (d.sdf) {
        const contour = skullContour(skull, cameraOf(pose), sampleCount);
        for (let k = 0; k < sampleCount; k++) {
          if (!contour || !gates[v][k]) { out[p++] = 0; continue; }
          const [u, w] = project(intr, pose, contour[k]);
          out[p++] = Number.isFinite(u) && Number.isFinite(w) ? silhouetteResidual(d.sdf, u * d.sdfScale, w * d.sdfScale) / d.sdfScale / silhouetteSigma : 0;
        }
        for (const index of d.anchors) {
          const [u, w] = project(intr, pose, shape[index]);
          out[p++] = Number.isFinite(u) && Number.isFinite(w) ? sampleField(d.sdf, u * d.sdfScale, w * d.sdfScale) / d.sdfScale / silhouetteSigma : 0;
        }
      }
    }
    for (let j = 0; j < M; j++) {
      const o = shapeOffset + 3 * j;
      for (let c = 0; c < 3; c++) {
        let mean = 0;
        for (const neighbour of graph[j]) mean += x[shapeOffset + 3 * neighbour + c];
        out[p++] = graph[j].length ? (x[o + c] - mean / graph[j].length) / laplacianSigma : 0;
      }
    }
    // Ridge on the landmark offsets (all 468, equal weight): it fixes the gauge, i.e. which of the equivalent
    // (head pose, shape) pairs is returned: the one whose offsets from the initial shape have no rigid component.
    for (let i = 0; i < N; i++) {
      out[p++] = (shape[i][0] - base[i][0]) / ridgeSigma;
      out[p++] = (shape[i][1] - base[i][1]) / ridgeSigma;
      out[p++] = (shape[i][2] - base[i][2]) / ridgeSigma;
    }
    // Gauge constraint: the offsets have no rigid component (sum o = 0, sum p x o = 0, p = initial shape).
    {
      let sx = 0, sy = 0, sz = 0, rx = 0, ry = 0, rz = 0;
      for (let i = 0; i < N; i++) {
        const ox = shape[i][0] - base[i][0], oy = shape[i][1] - base[i][1], oz = shape[i][2] - base[i][2];
        const px = base[i][0] - centroid[0], py = base[i][1] - centroid[1], pz = base[i][2] - centroid[2];
        sx += ox; sy += oy; sz += oz;
        rx += py * oz - pz * oy; ry += pz * ox - px * oz; rz += px * oy - py * ox;
      }
      const translationSigma = 1e-5 * faceW * N, rotationSigma = 1e-5 * faceW * faceW * N / 2;
      out[p++] = sx / translationSigma; out[p++] = sy / translationSigma; out[p++] = sz / translationSigma;
      out[p++] = rx / rotationSigma; out[p++] = ry / rotationSigma; out[p++] = rz / rotationSigma;
    }
    // Weak ridge on the control offsets, for conditioning only.
    for (let j = 0; j < 3 * M; j++) out[p++] = x[shapeOffset + j] / (10 * ridgeSigma);
    for (let v = 0; v < V; v++) out[p++] = (x[PER_VIEW * v + 6] - focal0[v]) / Math.max(1e-3, priorIntr[v].sigmaRel);
    // Weak prior on the rotation increment of each view: a view with only a silhouette cannot turn freely
    // (the skull contour is nearly symmetric about the vertical axis).
    for (let v = 0; v < V; v++) for (let c = 0; c < 3; c++) out[p++] = x[PER_VIEW * v + c] / rotationSigmas[v][c];
    const s0 = [skull0.cy, skull0.cz, skull0.a, skull0.b, skull0.c];
    const sigma = [.1 * faceH, .1 * faceH, .3 * skull0.a, .3 * skull0.b, .3 * skull0.c];
    for (let k = 0; k < 5; k++) out[p++] = (x[skullOffset + k] - s0[k]) / sigma[k];
    if (p !== total) throw new Error(`fitHead: residual layout mismatch (${p} written, ${total} allocated)`);
    return out;
  };

  const x0 = new Float64Array(n);
  for (let v = 0; v < V; v++) x0[PER_VIEW * v + 6] = focal0[v];
  x0.set([skull0.cy, skull0.cz, skull0.a, skull0.b, skull0.c], skullOffset);
  const lower = new Float64Array(n).fill(-Infinity), upper = new Float64Array(n).fill(Infinity);
  for (let v = 0; v < V; v++) {
    const sigma = Math.max(1e-3, priorIntr[v].sigmaRel);
    lower[PER_VIEW * v + 6] = focal0[v] - 2 * sigma; upper[PER_VIEW * v + 6] = focal0[v] + 2 * sigma;
  }
  // Trust region per iteration: about 6 degrees of rotation, 5% of the distance, 5% focal, a tenth of the face width.
  const maxStep = new Float64Array(n).fill(.1 * faceW);
  for (let v = 0; v < V; v++) {
    const distance = norm3(cameraOf(initialPoses[v]));
    maxStep.fill(.1, PER_VIEW * v, PER_VIEW * v + 3);
    maxStep.fill(.05 * distance, PER_VIEW * v + 3, PER_VIEW * v + 6);
    maxStep[PER_VIEW * v + 6] = .05;
  }
  lower.set([skull0.cy - .25 * faceH, skull0.cz - .25 * faceH, .6 * skull0.a, .6 * skull0.b, .6 * skull0.c], skullOffset);
  upper.set([skull0.cy + .25 * faceH, skull0.cz + .25 * faceH, 1.6 * skull0.a, 1.6 * skull0.b, 1.6 * skull0.c], skullOffset);

  // The silhouette gates depend on the current estimate: computed before each pass.
  const updateGates = (x: ArrayLike<number>) => {
    const shape = shapeAt(x), skull = unpackSkull(x);
    for (let v = 0; v < V; v++) {
      if (!data[v].sdf) continue;
      const pose = unpackPose(x, v), intr = unpackIntrinsics(x, v);
      const hull = convexHull(shape.map(point => project(intr, pose, point).slice(0, 2) as Vec2).filter(q => Number.isFinite(q[0]) && Number.isFinite(q[1])));
      const contour = skullContour(skull, cameraOf(pose), sampleCount);
      for (let k = 0; k < sampleCount; k++) {
        if (!contour) { gates[v][k] = 0; continue; }
        const [u, w] = project(intr, pose, contour[k]);
        const onImage = u > 3 && w > 3 && u < views[v].width - 3 && w < views[v].height - 3;
        gates[v][k] = onImage && !insideHull(hull, u, w, -2) ? 1 : 0;
      }
    }
  };

  let x: Float64Array = x0;
  updateGates(x);
  const first = levenbergMarquardt(residuals, x, { maxIterations: options.maxIterations ?? 40, huber, lower, upper, maxStep, ftol: 1e-7 });
  x = first.x;
  updateGates(x);
  const second = levenbergMarquardt(residuals, x, { maxIterations: Math.ceil((options.maxIterations ?? 40) / 2), huber, lower, upper, maxStep, ftol: 1e-8 });
  x = second.x;
  updateGates(x);

  // Final report with unweighted pixel errors.
  const shape = shapeAt(x), skull = unpackSkull(x);
  const poses = views.map((_, v) => unpackPose(x, v));
  const finalIntrinsics = views.map((view, v) => {
    const fitted = unpackIntrinsics(x, v);
    return view.intrinsics.status === 'prior' ? { ...fitted, status: 'fitted' as const } : fitted;
  });
  const reports: FitViewReport[] = views.map((view, v) => {
    const d = data[v];
    let lmSum = 0;
    for (let k = 0; k < d.index.length; k++) {
      const [u, w] = project(finalIntrinsics[v], poses[v], shape[d.index[k]]);
      lmSum += (u - d.obs[2 * k]) ** 2 + (w - d.obs[2 * k + 1]) ** 2;
    }
    let silSum = 0, silCount = 0;
    if (d.sdf) {
      const contour = skullContour(skull, cameraOf(poses[v]), sampleCount);
      for (let k = 0; k < sampleCount && contour; k++) {
        if (!gates[v][k]) continue;
        const [u, w] = project(finalIntrinsics[v], poses[v], contour[k]);
        const value = silhouetteResidual(d.sdf, u * d.sdfScale, w * d.sdfScale) / d.sdfScale;
        silSum += value * value; silCount++;
      }
    }
    return {
      role: view.role,
      landmarkCount: d.index.length,
      landmarkRmsPx: d.index.length ? Math.sqrt(lmSum / d.index.length) : 0,
      silhouetteCount: silCount,
      silhouetteRmsPx: silCount ? Math.sqrt(silSum / silCount) : 0,
      focalRatio: finalIntrinsics[v].fx / view.intrinsics.fx,
    };
  });
  return {
    poses,
    intrinsics: finalIntrinsics,
    landmarks3D: shape,
    skull,
    report: {
      views: reports,
      iterations: first.iterations + second.iterations,
      converged: second.converged,
      initialCost: first.initialCost,
      cost: second.cost,
      timeMs: performance.now() - started,
    },
  };
}

function mulVec(m: Mat3, v: Vec3): Vec3 {
  return [m[0] * v[0] + m[1] * v[1] + m[2] * v[2], m[3] * v[0] + m[4] * v[1] + m[5] * v[2], m[6] * v[0] + m[7] * v[1] + m[8] * v[2]];
}
