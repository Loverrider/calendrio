export type RGB = [number, number, number];

/** viridis sampled at 10 equispaced stops (perceptually uniform, colour-blind safe). */
const VIRIDIS_HEX = [
  '#440154', '#482878', '#3E4A89', '#31688E', '#26828E',
  '#1F9E89', '#35B779', '#6DCD59', '#B4DE2C', '#FDE725',
];
/** magma sampled at 10 equispaced stops. */
const MAGMA_HEX = [
  '#000004', '#180F3E', '#451077', '#721F81', '#9F2F7F',
  '#CD4071', '#F1605D', '#FD9567', '#FEC98D', '#FCFDBF',
];

function hexToRgb(h: string): RGB {
  const n = parseInt(h.slice(1), 16);
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
}

const VIRIDIS = VIRIDIS_HEX.map(hexToRgb);
const MAGMA = MAGMA_HEX.map(hexToRgb);

export type ColormapName = 'viridis' | 'magma';

function sample(stops: RGB[], t: number): RGB {
  if (!Number.isFinite(t)) t = 0;
  const x = Math.min(1, Math.max(0, t)) * (stops.length - 1);
  const i = Math.min(stops.length - 2, Math.floor(x));
  const f = x - i;
  const a = stops[i];
  const b = stops[i + 1];
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
}

export function viridis(t: number): RGB {
  return sample(VIRIDIS, t);
}
export function magma(t: number): RGB {
  return sample(MAGMA, t);
}
export function colormap(name: ColormapName, t: number): RGB {
  return name === 'magma' ? magma(t) : viridis(t);
}

/** Map a value into [0,1] given a range; degenerate ranges map to 0. */
export function normalize(value: number, min: number, max: number): number {
  if (!(max > min)) return 0;
  return Math.min(1, Math.max(0, (value - min) / (max - min)));
}

export function rgbToCss([r, g, b]: RGB): string {
  return `rgb(${Math.round(r * 255)}, ${Math.round(g * 255)}, ${Math.round(b * 255)})`;
}

/** CSS linear-gradient for legends (bottom = low, top = high when direction is 'to top'). */
export function gradientCss(name: ColormapName, direction = 'to top', steps = 12): string {
  const stops: string[] = [];
  for (let i = 0; i < steps; i++) {
    const t = i / (steps - 1);
    stops.push(`${rgbToCss(colormap(name, t))} ${(t * 100).toFixed(1)}%`);
  }
  return `linear-gradient(${direction}, ${stops.join(', ')})`;
}
