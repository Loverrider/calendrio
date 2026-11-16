import type { ViewerEngine } from './ViewerEngine';

/** Live engines by viewport id ('main' | 'before' | 'after'), for PNG export. */
export const engineRegistry = new Map<string, ViewerEngine>();

/** Render all live viewports (side by side if more than one) into one PNG data URL. */
export function captureViewports(): string | null {
  const order = ['before', 'main', 'after'];
  const engines = order.map((id) => engineRegistry.get(id)).filter((e): e is ViewerEngine => !!e);
  if (engines.length === 0) return null;
  if (engines.length === 1) return engines[0].screenshot();
  const canvases = engines.map((e) => e.renderForCapture());
  const w = canvases.reduce((a, c) => a + c.width, 0);
  const h = Math.max(...canvases.map((c) => c.height));
  const out = document.createElement('canvas');
  out.width = w;
  out.height = h;
  const ctx = out.getContext('2d');
  if (!ctx) return null;
  let x = 0;
  for (const c of canvases) {
    ctx.drawImage(c, x, 0);
    x += c.width;
  }
  return out.toDataURL('image/png');
}
