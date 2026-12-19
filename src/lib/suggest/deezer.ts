import "server-only";
import { z } from "zod";
import type { AttractionHit } from "@/lib/contracts";
import { getJson } from "./http";
import { safeImageUrl } from "./image-url";
import { normalizeName } from "./normalize";

const BASE = "https://api.deezer.com/search/artist";
const MIN_FANS = 500;

const response = z.object({
  data: z.array(z.unknown()),
});
const artist = z.object({
  id: z.union([z.number(), z.string()]),
  name: z.string(),
  nb_fan: z.number().optional(),
  picture_medium: z.string().optional(),
});

const fans = new Intl.NumberFormat("it-IT", { notation: "compact", maximumFractionDigits: 1 });

/** "4,1 Mln fan" nel formato compatto italiano. */
export function formatFans(n: number): string {
  return fans.format(n);
}

export function mapDeezer(json: unknown, query: string): AttractionHit[] {
  const parsed = response.safeParse(json);
  if (!parsed.success) return [];
  const q = normalizeName(query);
  const rows: { hit: AttractionHit; fans: number }[] = [];
  for (const raw of parsed.data.data) {
    const r = artist.safeParse(raw);
    if (!r.success) continue;
    const name = r.data.name.trim();
    if (!name) continue;
    const nb = r.data.nb_fan ?? 0;
    if (nb < MIN_FANS && normalizeName(name) !== q) continue;
    rows.push({
      fans: nb,
      hit: {
        id: null,
        name,
        imageUrl: safeImageUrl(r.data.picture_medium),
        subtitle: nb > 0 ? `Artista · ${formatFans(nb)} fan` : "Artista",
        kind: "artist",
        source: "deezer",
        fans: nb,
      },
    });
  }
  return rows.sort((a, b) => b.fans - a.fans).map((r) => r.hit);
}

export async function searchDeezer(query: string, fetchImpl: typeof fetch): Promise<AttractionHit[]> {
  const params = new URLSearchParams({ q: query, limit: "25" });
  const json = await getJson(`${BASE}?${params}`, response, fetchImpl);
  return json ? mapDeezer(json, query) : [];
}
