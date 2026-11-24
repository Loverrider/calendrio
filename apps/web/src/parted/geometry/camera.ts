// Perspective cameras for the Parted geometry pipeline.
//
// Conventions (see schema/README.md):
//  - Scene axes: right-handed, +Y up, the face looks towards +Z (three.js convention).
//  - Camera frame: OpenCV, x right, y down, z forward (looking at the scene). p_camera = R p_scene + t.
//  - Pixels: u to the right, v down, the centre of the top-left pixel is (0.5, 0.5). Square pixels, the
//    principal point is the image centre, lens distortion is ignored (declared limitation).
//  - Bench yaw/pitch: yaw 0 = frontal, positive yaw = camera towards the subject's right (-x), positive
//    pitch = camera above the target. Same formula as benchCamera.ts.
// Matrices are plain row-major arrays of 9 numbers (3x3) or 12 numbers (3x4).

export type Vec2 = [number, number];
export type Vec3 = [number, number, number];
export type Mat3 = number[];
export type Quaternion = [number, number, number, number]; // x, y, z, w

export type IntrinsicsStatus = 'exif' | 'prior' | 'fitted' | 'measured';
export type Intrinsics = {
  fx: number; fy: number; cx: number; cy: number;
  status: IntrinsicsStatus;
  // 1-sigma relative uncertainty of the focal length.
  sigmaRel: number;
};
export type Pose = { R: Mat3; t: Vec3 };

export const FULL_FRAME_DIAGONAL_MM = 43.27;
export const PRIOR_FOCAL_35MM = 50;
export const PRIOR_SIGMA_REL = 0.4;
export const EXIF_SIGMA_REL = 0.03;
export const MEASURED_SIGMA_REL = 0.02;

const toRad = Math.PI / 180;
const toDeg = 180 / Math.PI;

// ---------- small linear algebra ----------

export const add3 = (a: Vec3, b: Vec3): Vec3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
export const sub3 = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
export const scale3 = (a: Vec3, s: number): Vec3 => [a[0] * s, a[1] * s, a[2] * s];
export const dot3 = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const cross3 = (a: Vec3, b: Vec3): Vec3 => [
  a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0],
];
export const norm3 = (a: Vec3) => Math.hypot(a[0], a[1], a[2]);
export const normalize3 = (a: Vec3): Vec3 => {
  const n = norm3(a);
  return n > 0 ? [a[0] / n, a[1] / n, a[2] / n] : [0, 0, 0];
};

export const identity3 = (): Mat3 => [1, 0, 0, 0, 1, 0, 0, 0, 1];
export const transpose3 = (m: Mat3): Mat3 => [m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8]];
export const mul3 = (a: Mat3, b: Mat3): Mat3 => {
  const out = new Array<number>(9);
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) {
    out[i * 3 + j] = a[i * 3] * b[j] + a[i * 3 + 1] * b[3 + j] + a[i * 3 + 2] * b[6 + j];
  }
  return out;
};
export const mulVec3 = (m: Mat3, v: Vec3): Vec3 => [
  m[0] * v[0] + m[1] * v[1] + m[2] * v[2],
  m[3] * v[0] + m[4] * v[1] + m[5] * v[2],
  m[6] * v[0] + m[7] * v[1] + m[8] * v[2],
];

// Rodrigues: rotation matrix of the rotation vector w (axis * angle, radians).
export function rotationFromVector(w: ArrayLike<number>): Mat3 {
  const x = w[0], y = w[1], z = w[2];
  const theta2 = x * x + y * y + z * z;
  const theta = Math.sqrt(theta2);
  // sin(t)/t and (1-cos(t))/t^2 with series for small angles.
  const a = theta < 1e-5 ? 1 - theta2 / 6 : Math.sin(theta) / theta;
  const b = theta < 1e-5 ? .5 - theta2 / 24 : (1 - Math.cos(theta)) / theta2;
  return [
    1 - b * (y * y + z * z), b * x * y - a * z, b * x * z + a * y,
    b * x * y + a * z, 1 - b * (x * x + z * z), b * y * z - a * x,
    b * x * z - a * y, b * y * z + a * x, 1 - b * (x * x + y * y),
  ];
}

export function quaternionFromMatrix(m: Mat3): Quaternion {
  const trace = m[0] + m[4] + m[8];
  let x: number, y: number, z: number, w: number;
  if (trace > 0) {
    const s = Math.sqrt(trace + 1) * 2;
    w = s / 4; x = (m[7] - m[5]) / s; y = (m[2] - m[6]) / s; z = (m[3] - m[1]) / s;
  } else if (m[0] > m[4] && m[0] > m[8]) {
    const s = Math.sqrt(1 + m[0] - m[4] - m[8]) * 2;
    w = (m[7] - m[5]) / s; x = s / 4; y = (m[1] + m[3]) / s; z = (m[2] + m[6]) / s;
  } else if (m[4] > m[8]) {
    const s = Math.sqrt(1 + m[4] - m[0] - m[8]) * 2;
    w = (m[2] - m[6]) / s; x = (m[1] + m[3]) / s; y = s / 4; z = (m[5] + m[7]) / s;
  } else {
    const s = Math.sqrt(1 + m[8] - m[0] - m[4]) * 2;
    w = (m[3] - m[1]) / s; x = (m[2] + m[6]) / s; y = (m[5] + m[7]) / s; z = s / 4;
  }
  const n = Math.hypot(x, y, z, w);
  return [x / n, y / n, z / n, w / n];
}

export function matrixFromQuaternion(q: ArrayLike<number>): Mat3 {
  const n = Math.hypot(q[0], q[1], q[2], q[3]);
  const x = q[0] / n, y = q[1] / n, z = q[2] / n, w = q[3] / n;
  return [
    1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
    2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
    2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y),
  ];
}

// Rotation vector (axis * angle, angle in [0, pi]) of a rotation matrix.
export function rotationToVector(m: Mat3): Vec3 {
  let q = quaternionFromMatrix(m);
  if (q[3] < 0) q = [-q[0], -q[1], -q[2], -q[3]];
  const s = Math.hypot(q[0], q[1], q[2]);
  if (s < 1e-12) return [0, 0, 0];
  const angle = 2 * Math.atan2(s, q[3]);
  return [q[0] / s * angle, q[1] / s * angle, q[2] / s * angle];
}

// Angle in degrees of the rotation taking a to b.
export function rotationAngleDeg(a: Mat3, b: Mat3): number {
  const m = mul3(transpose3(a), b);
  const cos = Math.max(-1, Math.min(1, (m[0] + m[4] + m[8] - 1) / 2));
  // atan2 form keeps the precision near 0 degrees.
  const sin = Math.hypot(m[7] - m[5], m[2] - m[6], m[3] - m[1]) / 2;
  return Math.atan2(sin, cos) * toDeg;
}

// ---------- intrinsics ----------

export const focalPxFrom35 = (f35: number, width: number, height: number) => f35 * Math.hypot(width, height) / FULL_FRAME_DIAGONAL_MM;
export const focal35FromPx = (focalPx: number, width: number, height: number) => focalPx * FULL_FRAME_DIAGONAL_MM / Math.hypot(width, height);

export function intrinsicsFromFocalPx(focalPx: number, width: number, height: number, status: IntrinsicsStatus, sigmaRel: number): Intrinsics {
  return { fx: focalPx, fy: focalPx, cx: width / 2, cy: height / 2, status, sigmaRel };
}

export function intrinsicsFromFocal35(f35: number, width: number, height: number, status: IntrinsicsStatus = 'exif', sigmaRel = EXIF_SIGMA_REL): Intrinsics {
  return intrinsicsFromFocalPx(focalPxFrom35(f35, width, height), width, height, status, sigmaRel);
}

// Prior when nothing is known: 50 mm (35 mm equivalent) with +-40% uncertainty.
export function priorIntrinsics(width: number, height: number): Intrinsics {
  return intrinsicsFromFocal35(PRIOR_FOCAL_35MM, width, height, 'prior', PRIOR_SIGMA_REL);
}

export type ExifFocal = { focalLengthIn35mm?: number };

// width/height are the pixel dimensions of the image the landmarks live in (same aspect as the original).
export function intrinsicsFromExif(exif: ExifFocal | undefined, width: number, height: number): Intrinsics {
  const f35 = exif?.focalLengthIn35mm;
  if (f35 !== undefined && Number.isFinite(f35) && f35 > 4 && f35 < 600) return intrinsicsFromFocal35(f35, width, height, 'exif');
  return priorIntrinsics(width, height);
}

export const withFocalPx = (intr: Intrinsics, focalPx: number, status: IntrinsicsStatus = 'fitted', sigmaRel = intr.sigmaRel): Intrinsics =>
  ({ ...intr, fx: focalPx, fy: focalPx, status, sigmaRel });

// ---------- projection ----------

export const toCamera = (pose: Pose, p: Vec3): Vec3 => add3(mulVec3(pose.R, p), pose.t);
export const cameraToScene = (pose: Pose, pc: Vec3): Vec3 => mulVec3(transpose3(pose.R), sub3(pc, pose.t));
export const cameraCenter = (pose: Pose): Vec3 => scale3(mulVec3(transpose3(pose.R), pose.t), -1);

// [u, v, depth] of a scene point. Points at or behind the camera plane give non-finite u, v.
export function project(intr: Intrinsics, pose: Pose, p: Vec3): Vec3 {
  const pc = toCamera(pose, p);
  if (pc[2] <= 1e-12) return [NaN, NaN, pc[2]];
  return [intr.fx * pc[0] / pc[2] + intr.cx, intr.fy * pc[1] / pc[2] + intr.cy, pc[2]];
}

// Camera-space point at the given depth (z) behind pixel (u, v).
export const unprojectCamera = (intr: Intrinsics, u: number, v: number, depth: number): Vec3 =>
  [(u - intr.cx) / intr.fx * depth, (v - intr.cy) / intr.fy * depth, depth];

export const unproject = (intr: Intrinsics, pose: Pose, u: number, v: number, depth: number): Vec3 =>
  cameraToScene(pose, unprojectCamera(intr, u, v, depth));

// Ray through pixel (u, v) in scene coordinates.
export function pixelRay(intr: Intrinsics, pose: Pose, u: number, v: number): { origin: Vec3; direction: Vec3 } {
  const origin = cameraCenter(pose);
  const direction = normalize3(sub3(unproject(intr, pose, u, v, 1), origin));
  return { origin, direction };
}

// 3x4 matrix P = K [R | t], row-major, mapping homogeneous scene points to homogeneous pixels.
export function projectionMatrix(intr: Intrinsics, pose: Pose): number[] {
  const { R, t } = pose;
  const row = (f: number, c: number, i: number) => [f * R[i * 3] + c * R[6], f * R[i * 3 + 1] + c * R[7], f * R[i * 3 + 2] + c * R[8], f * t[i] + c * t[2]];
  return [...row(intr.fx, intr.cx, 0), ...row(intr.fy, intr.cy, 1), R[6], R[7], R[8], t[2]];
}

export function projectWithMatrix(P: ArrayLike<number>, p: Vec3): Vec3 {
  const w = P[8] * p[0] + P[9] * p[1] + P[10] * p[2] + P[11];
  return [
    (P[0] * p[0] + P[1] * p[1] + P[2] * p[2] + P[3]) / w,
    (P[4] * p[0] + P[5] * p[1] + P[6] * p[2] + P[7]) / w,
    w,
  ];
}

// ---------- look-at, bench yaw/pitch, three.js ----------

export function poseLookAt(position: Vec3, target: Vec3, up: Vec3 = [0, 1, 0], rollDeg = 0): Pose {
  const z = normalize3(sub3(target, position));
  const x = normalize3(cross3(z, up));
  const y = cross3(z, x);
  let R = [...x, ...y, ...z];
  if (rollDeg !== 0) {
    const c = Math.cos(rollDeg * toRad), s = Math.sin(rollDeg * toRad);
    R = mul3([c, -s, 0, s, c, 0, 0, 0, 1], R);
  }
  return { R, t: scale3(mulVec3(R, position), -1) };
}

export function benchPosition(yawDeg: number, pitchDeg: number, distance: number, target: Vec3 = [0, 0, 0]): Vec3 {
  const yaw = yawDeg * toRad, pitch = pitchDeg * toRad;
  return [
    target[0] - distance * Math.cos(pitch) * Math.sin(yaw),
    target[1] + distance * Math.sin(pitch),
    target[2] + distance * Math.cos(pitch) * Math.cos(yaw),
  ];
}

export const poseFromYawPitch = (yawDeg: number, pitchDeg: number, distance: number, target: Vec3 = [0, 0, 0], rollDeg = 0): Pose =>
  poseLookAt(benchPosition(yawDeg, pitchDeg, distance, target), target, [0, 1, 0], rollDeg);

export type YawPitch = { yawDeg: number; pitchDeg: number; rollDeg: number; distance: number };

// Bench yaw/pitch/roll/distance of a camera relative to a target point (inverse of poseFromYawPitch).
export function yawPitchFromPose(pose: Pose, target: Vec3 = [0, 0, 0]): YawPitch {
  const position = cameraCenter(pose);
  const d = sub3(position, target);
  const distance = norm3(d);
  const pitchDeg = Math.asin(Math.max(-1, Math.min(1, d[1] / distance))) * toDeg;
  const yawDeg = Math.atan2(-d[0], d[2]) * toDeg;
  const base = poseLookAt(position, target);
  const m = mul3(pose.R, transpose3(base.R));
  return { yawDeg, pitchDeg, rollDeg: Math.atan2(m[3], m[0]) * toDeg, distance };
}

export type ThreeCameraParams = {
  fovYDeg: number;
  aspect: number;
  position: Vec3;
  quaternion: Quaternion;
};

// three.js cameras look along -z with +y up, so the camera-to-world rotation is R^T * diag(1, -1, -1).
export function toThreeCamera(intr: Intrinsics, pose: Pose, width: number, height: number): ThreeCameraParams {
  const camToWorld = mul3(transpose3(pose.R), [1, 0, 0, 0, -1, 0, 0, 0, -1]);
  return {
    fovYDeg: 2 * Math.atan(height / (2 * intr.fy)) * toDeg,
    aspect: width / height,
    position: cameraCenter(pose),
    quaternion: quaternionFromMatrix(camToWorld),
  };
}

export function fromThreeCamera(params: { fovYDeg: number; position: ArrayLike<number>; quaternion: ArrayLike<number> }, width: number, height: number, status: IntrinsicsStatus = 'fitted', sigmaRel = 0): { intrinsics: Intrinsics; pose: Pose } {
  const camToWorld = matrixFromQuaternion(params.quaternion);
  const R = mul3([1, 0, 0, 0, -1, 0, 0, 0, -1], transpose3(camToWorld));
  const position: Vec3 = [params.position[0], params.position[1], params.position[2]];
  const focal = height / 2 / Math.tan(params.fovYDeg * toRad / 2);
  return {
    intrinsics: intrinsicsFromFocalPx(focal, width, height, status, sigmaRel),
    pose: { R, t: scale3(mulVec3(R, position), -1) },
  };
}
