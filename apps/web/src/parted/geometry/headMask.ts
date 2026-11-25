// Segmenter masks sometimes contain extra blobs (the segmenter may hallucinate body parts on a plain background,
// which happens with small heads). For the v2 geometry only the connected component of the head is kept: the
// foreground component (labels 1..3, 4-connected) with the most hair pixels, or the largest one without hair.

const isForeground = (value: number) => value >= 1 && value <= 3;

export type HeadMask = { mask: Uint8Array; kept: number; removed: number; components: number };

export function keepHeadComponent(source: Uint8Array, width: number, height: number): HeadMask {
  const size = width * height;
  const component = new Int32Array(size).fill(-1);
  const stack = new Int32Array(size);
  const stats: Array<{ area: number; hair: number }> = [];
  for (let start = 0; start < size; start++) {
    if (component[start] >= 0 || !isForeground(source[start])) continue;
    const id = stats.length;
    const entry = { area: 0, hair: 0 };
    let top = 0;
    stack[top++] = start;
    component[start] = id;
    while (top) {
      const index = stack[--top];
      entry.area++;
      if (source[index] === 1) entry.hair++;
      const x = index % width;
      const neighbours = [x > 0 ? index - 1 : -1, x < width - 1 ? index + 1 : -1, index >= width ? index - width : -1, index + width < size ? index + width : -1];
      for (const next of neighbours) {
        if (next < 0 || component[next] >= 0 || !isForeground(source[next])) continue;
        component[next] = id;
        stack[top++] = next;
      }
    }
    stats.push(entry);
  }
  if (stats.length <= 1) return { mask: source, kept: stats.length ? stats[0].area : 0, removed: 0, components: stats.length };
  let best = 0;
  stats.forEach((entry, id) => {
    const better = entry.hair !== stats[best].hair ? entry.hair > stats[best].hair : entry.area > stats[best].area;
    if (better) best = id;
  });
  const mask = new Uint8Array(size);
  let removed = 0;
  for (let i = 0; i < size; i++) {
    if (component[i] === best) mask[i] = source[i];
    else if (component[i] >= 0) removed++;
  }
  return { mask, kept: stats[best].area, removed, components: stats.length };
}
