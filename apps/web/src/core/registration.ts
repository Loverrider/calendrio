import type { RegistrationRequest, Vec3 } from '../api/types';

export function parseRegistrationPoints(text: string, required: boolean): Partial<RegistrationRequest> {
  if (!text.trim()) {
    if (required) throw new Error('Enter paired landmarks in LPS millimetres.');
    return {};
  }
  const data: unknown = JSON.parse(text);
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('Landmarks must be a JSON object.');
  const obj = data as Record<string, unknown>;
  const allowed = ['fixed', 'moving', 'validation_fixed', 'validation_moving'];
  if (Object.keys(obj).some((key) => !allowed.includes(key))) throw new Error('Use fixed, moving, validation_fixed and validation_moving keys.');
  const result: Partial<RegistrationRequest> = {};
  const pairs = [
    ['fixed', 'moving', 'fixed_landmarks_mm', 'moving_landmarks_mm', 3],
    ['validation_fixed', 'validation_moving', 'validation_fixed_mm', 'validation_moving_mm', 1],
  ] as const;
  for (const [a, b, targetA, targetB, minimum] of pairs) {
    if (obj[a] === undefined && obj[b] === undefined) {
      if (required && a === 'fixed') throw new Error('Both fixed and moving landmarks are required.');
      continue;
    }
    const valid = (v: unknown): v is Vec3[] =>
      Array.isArray(v) && v.length >= minimum && v.length <= 2000 &&
      v.every((p: unknown) => Array.isArray(p) && p.length === 3 &&
        p.every((n: unknown) => typeof n === 'number' && Number.isFinite(n)));
    const av = obj[a], bv = obj[b];
    if (!valid(av) || !valid(bv) || av.length !== bv.length) {
      throw new Error(`${a} and ${b} need equal counts of at least ${minimum} finite [x,y,z] points.`);
    }
    result[targetA] = av;
    result[targetB] = bv;
  }
  return result;
}
