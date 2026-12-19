import "server-only";
import { z } from "zod";
import type { AttractionHit, FollowCategory } from "@/lib/contracts";
import { getJson } from "./http";
import { safeImageUrl } from "./image-url";

const BASE = "https://it.wikipedia.org/w/rest.php/v1/search/title";
const PAGE_BASE = "https://it.wikipedia.org/w/rest.php/v1/search/page";

const response = z.object({ pages: z.array(z.unknown()) });
const page = z.object({
  title: z.string(),
  description: z.string().nullish(),
  thumbnail: z.object({ url: z.string() }).nullish(),
});

const MAX_SUBTITLE = 60;

function thumb(url: string | undefined): string | null {
  if (!url) return null;
  const abs = url.startsWith("//") ? `https:${url}` : url;
  return safeImageUrl(abs.replace("/60px-", "/120px-"));
}

function cap(s: string): string {
  return s.length <= MAX_SUBTITLE ? s : `${s.slice(0, MAX_SUBTITLE - 1).trimEnd()}…`;
}

/** Descrizioni che indicano una pagina sportiva (ricerca sport). */
const SPORT_RE = /calci|squadra|club|societ[aà] (sportiva|calcistica|polisportiva|cestistica|pallavolistica|ciclistica)|tennist|pilota|ciclist|atlet|cestist|pallavolist|rugbist|nuotat|sciat|motocicl|scuderia|pugil|sportiv/i;
const PERSON_RE = /tennist|pilota|ciclist|atlet|cestist|pallavolist|rugbist|nuotat|sciat|pugil|calciat/i;
const SPORT_TERMS = "calcio OR squadra OR club OR tennista OR pilota OR atleta";

/** Toglie il qualificatore finale tra parentesi ("Zelig (film)" -> "Zelig"): serve il nome, non il titolo della pagina. */
function stripQualifier(title: string): string {
  return title.replace(/\s*\([^)]*\)\s*$/, "").trim();
}

export function mapWikipedia(json: unknown, category: FollowCategory): AttractionHit[] {
  const parsed = response.safeParse(json);
  if (!parsed.success) return [];
  const out: AttractionHit[] = [];
  for (const raw of parsed.data.pages) {
    const r = page.safeParse(raw);
    if (!r.success) continue;
    const name = stripQualifier(r.data.title.trim()) || r.data.title.trim();
    const description = r.data.description?.trim() ?? "";
    if (!name || /disambiguazione/i.test(description)) continue;
    const sport = category === "sport";
    if (sport && !SPORT_RE.test(description)) continue;
    out.push({
      id: null,
      name,
      imageUrl: thumb(r.data.thumbnail?.url),
      subtitle: description ? cap(description) : null,
      kind: sport ? (PERSON_RE.test(description) ? "athlete" : "team") : "other",
      source: "wikipedia",
    });
  }
  return out;
}

export async function searchWikipedia(query: string, category: FollowCategory, fetchImpl: typeof fetch): Promise<AttractionHit[]> {
  const sport = category === "sport";
  const params = new URLSearchParams(sport ? { q: `${query} ${SPORT_TERMS}`, limit: "10" } : { q: query, limit: "8" });
  const json = await getJson(`${sport ? PAGE_BASE : BASE}?${params}`, response, fetchImpl);
  return json ? mapWikipedia(json, category) : [];
}
