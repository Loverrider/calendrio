import { describe, expect, it } from 'vitest';
import { benchCameraPosition, cameraTarget, homeDistanceFor, yawFromTheta } from './benchCamera';

const [tx, ty, tz] = cameraTarget;
const around = (actual: number[], expected: number[]) => expected.forEach((value, i) => expect(actual[i]).toBeCloseTo(value, 9));

describe('benchCameraPosition', () => {
  it('puts the camera in front of the face at yaw 0', () => {
    around(benchCameraPosition(0, 0, 4), [tx, ty, tz + 4]);
  });

  it('moves towards the subject right (-x, the face looks to +z) for positive yaw', () => {
    around(benchCameraPosition(90, 0, 4), [tx - 4, ty, tz]);
  });

  it('moves towards the subject left (+x) for negative yaw', () => {
    around(benchCameraPosition(-90, 0, 4), [tx + 4, ty, tz]);
  });

  it('is behind the head at yaw 180', () => {
    around(benchCameraPosition(180, 0, 4), [tx, ty, tz - 4]);
  });

  it('puts the camera above the target for positive pitch and keeps the distance', () => {
    const position = benchCameraPosition(0, 35, 4);
    expect(position[1]).toBeGreaterThan(ty);
    expect(Math.hypot(position[0] - tx, position[1] - ty, position[2] - tz)).toBeCloseTo(4, 9);
    around(position, [tx, ty + 4 * Math.sin(35 * Math.PI / 180), tz + 4 * Math.cos(35 * Math.PI / 180)]);
  });

  it('puts the camera below the target for negative pitch', () => {
    expect(benchCameraPosition(0, -20, 4)[1]).toBeLessThan(ty);
  });
});

describe('conventions', () => {
  it('maps the scene theta values of the standard views to the benchmark yaw', () => {
    expect(yawFromTheta(0)).toBe(0);
    expect(yawFromTheta(-Math.PI / 2)).toBeCloseTo(90, 9);
    expect(yawFromTheta(Math.PI / 2)).toBeCloseTo(-90, 9);
    expect(Math.abs(yawFromTheta(Math.PI))).toBeCloseTo(180, 9);
  });

  it('keeps the standard minimum distance and widens it for narrow frames', () => {
    expect(homeDistanceFor(.8)).toBe(3.72);
    expect(homeDistanceFor(.5)).toBeCloseTo(5.1, 9);
  });
});
