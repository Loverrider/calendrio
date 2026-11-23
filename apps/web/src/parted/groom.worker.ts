import { allocateGroom, fillGroom, type GroomSurface } from './groom';
import type { HairProfile } from './hairProfile';

self.onmessage = ({ data }: MessageEvent<{ surface: GroomSurface; profile: HairProfile; count: number }>) => {
  const { surface, profile, count } = data;
  const groom = allocateGroom(count);
  for (let start = 0; start < count; start += 2048) {
    fillGroom(surface, profile, groom, start, Math.min(count, start + 2048));
  }
  self.postMessage(groom, { transfer: [groom.knots.buffer] });
};
