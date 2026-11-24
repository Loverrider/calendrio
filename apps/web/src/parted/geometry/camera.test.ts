import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { benchCameraPosition } from '../benchCamera';
import {
  cameraCenter, cameraToScene, focal35FromPx, focalPxFrom35, fromThreeCamera, intrinsicsFromExif, mul3, pixelRay,
  poseFromYawPitch, poseLookAt, priorIntrinsics, project, projectionMatrix, projectWithMatrix, rotationAngleDeg,
  rotationFromVector, rotationToVector, toThreeCamera, transpose3, unproject, yawPitchFromPose,
  type Pose, type Vec3,
} from './camera';

const near = (a: ArrayLike<number>, b: ArrayLike<number>, digits = 9) => {
  for (let i = 0; i < b.length; i++) expect(a[i]).toBeCloseTo(b[i], digits);
};

describe('intrinsics', () => {
  it('converts the 35 mm equivalent focal length with the diagonal 43.27 mm', () => {
    // 4000x3000 -> diagonal 5000 px; 26 mm eq -> 26 * 5000 / 43.27.
    const f = focalPxFrom35(26, 4000, 3000);
    expect(f).toBeCloseTo(26 * 5000 / 43.27, 9);
    expect(focal35FromPx(f, 4000, 3000)).toBeCloseTo(26, 9);
    const intr = intrinsicsFromExif({ focalLengthIn35mm: 26 }, 4000, 3000);
    expect(intr).toMatchObject({ status: 'exif', cx: 2000, cy: 1500 });
    expect(intr.fx).toBeCloseTo(f, 9);
    expect(intr.fy).toBe(intr.fx);
  });

  it('falls back to the 50 mm +-40% prior without usable EXIF', () => {
    for (const exif of [undefined, {}, { focalLengthIn35mm: 0 }, { focalLengthIn35mm: NaN }, { focalLengthIn35mm: 5000 }]) {
      const intr = intrinsicsFromExif(exif, 1000, 1500);
      expect(intr.status).toBe('prior');
      expect(intr.sigmaRel).toBe(0.4);
      expect(focal35FromPx(intr.fx, 1000, 1500)).toBeCloseTo(50, 9);
    }
    expect(priorIntrinsics(800, 600).status).toBe('prior');
  });
});

describe('rotations', () => {
  it('round-trips rotation vectors, including angles near 0 and pi', () => {
    for (const w of [[0, 0, 0], [1e-7, 0, 0], [0.3, -0.2, 0.5], [0, 2.9, 0], [Math.PI - 1e-6, 0, 0]] as Vec3[]) {
      const R = rotationFromVector(w);
      const back = rotationToVector(R);
      expect(rotationAngleDeg(rotationFromVector(back), R)).toBeLessThan(1e-6);
    }
    expect(rotationAngleDeg(rotationFromVector([0, 0, 0]), rotationFromVector([0.1, 0, 0]))).toBeCloseTo(0.1 * 180 / Math.PI, 8);
  });
});

describe('pose and projection', () => {
  const pose: Pose = poseLookAt([0.3, 0.2, 5], [0, 0, 0]);
  const intr = intrinsicsFromExif({ focalLengthIn35mm: 40 }, 1200, 1600);

  it('keeps R orthonormal with det +1 and the camera looking at the target', () => {
    const rtr = mul3(transpose3(pose.R), pose.R);
    near(rtr, [1, 0, 0, 0, 1, 0, 0, 0, 1]);
    const det = pose.R[0] * (pose.R[4] * pose.R[8] - pose.R[5] * pose.R[7])
      - pose.R[1] * (pose.R[3] * pose.R[8] - pose.R[5] * pose.R[6]) + pose.R[2] * (pose.R[3] * pose.R[7] - pose.R[4] * pose.R[6]);
    expect(det).toBeCloseTo(1, 12);
    const [u, v, z] = project(intr, pose, [0, 0, 0]);
    expect(u).toBeCloseTo(600, 9);
    expect(v).toBeCloseTo(800, 9);
    expect(z).toBeCloseTo(Math.hypot(0.3, 0.2, 5), 9);
  });

  it('round-trips project/unproject and agrees with the 3x4 matrix', () => {
    const P = projectionMatrix(intr, pose);
    for (const p of [[0.4, -0.3, 0.2], [-1, 1, -1], [0, 0, 0]] as Vec3[]) {
      const [u, v, z] = project(intr, pose, p);
      near(unproject(intr, pose, u, v, z), p, 9);
      near(projectWithMatrix(P, p), [u, v, z], 8);
      const ray = pixelRay(intr, pose, u, v);
      near(ray.origin, cameraCenter(pose));
      const along: Vec3 = [0, 1, 2].map(i => ray.origin[i] + ray.direction[i] * (z * 1.5)) as Vec3;
      near(project(intr, pose, along).slice(0, 2), [u, v], 8);
      near(cameraToScene(pose, [0, 0, 0]), cameraCenter(pose));
    }
  });

  it('matches a three.js PerspectiveCamera (< 1e-6 px)', () => {
    const width = 1200, height = 1600;
    const poses = [pose, poseFromYawPitch(-70, 15, 4, [0.1, 0.2, -0.3], 5), poseFromYawPitch(180, -20, 6)];
    for (const p of poses) {
      const params = toThreeCamera(intr, p, width, height);
      const camera = new THREE.PerspectiveCamera(params.fovYDeg, params.aspect, 0.1, 100);
      camera.position.set(...params.position);
      camera.quaternion.set(...params.quaternion);
      camera.updateMatrixWorld(true);
      camera.updateProjectionMatrix();
      for (const point of [[0.4, -0.3, 0.2], [-0.5, 0.6, -0.4], [0, 0, 0]] as Vec3[]) {
        const ndc = new THREE.Vector3(...point).project(camera);
        const [u, v] = project(intr, p, point);
        expect((ndc.x + 1) / 2 * width).toBeCloseTo(u, 6);
        expect((1 - ndc.y) / 2 * height).toBeCloseTo(v, 6);
      }
      const back = fromThreeCamera(params, width, height);
      expect(back.intrinsics.fy).toBeCloseTo(intr.fy, 6);
      expect(rotationAngleDeg(back.pose.R, p.R)).toBeLessThan(1e-6);
      near(back.pose.t, p.t, 8);
    }
  });
});

describe('bench yaw/pitch convention', () => {
  it('places cameras like benchCameraPosition and inverts back', () => {
    const target: Vec3 = [0, 0.603, -0.1];
    for (const [yaw, pitch, distance] of [[0, 0, 4], [90, 0, 4], [-90, 0, 4], [180, 0, 4], [30, 35, 3.7], [-120, -10, 5]]) {
      const pose = poseFromYawPitch(yaw, pitch, distance, target);
      near(cameraCenter(pose), benchCameraPosition(yaw, pitch, distance, target), 9);
      const back = yawPitchFromPose(pose, target);
      expect(back.distance).toBeCloseTo(distance, 9);
      expect(back.pitchDeg).toBeCloseTo(pitch, 9);
      expect(Math.abs(back.rollDeg)).toBeLessThan(1e-9);
      expect(Math.cos((back.yawDeg - yaw) * Math.PI / 180)).toBeCloseTo(1, 9);
    }
  });

  it('recovers a roll angle and points the camera at the target', () => {
    const pose = poseFromYawPitch(25, 5, 3, [0, 0, 0], 7);
    expect(yawPitchFromPose(pose).rollDeg).toBeCloseTo(7, 9);
    const [u, v] = project(intrinsicsFromExif({ focalLengthIn35mm: 35 }, 1000, 1000), pose, [0, 0, 0]);
    expect(u).toBeCloseTo(500, 9);
    expect(v).toBeCloseTo(500, 9);
  });
});
