import "server-only";
import { z } from "zod";
import { localDateKey, romeMidnightIso } from "@/lib/dates";
import { defaultKindFor, type AttractionHit, type FollowCategory } from "@/lib/contracts";
import { safeImageUrl } from "@/lib/suggest/image-url";
import { segmentIdsFor, TM_SEGMENTS, topicKeysFromClassification } from "@/lib/topics";
import type { AttractionEventQuery, AttractionQuery, EventProvider, EventQuery, ExternalEvent, ProviderResult } from "./types";

const BASE = "https://app.ticketmaster.com/discovery/v2/events.json";
const ATTRACTIONS_BASE = "https://app.ticketmaster.com/discovery/v2/attractions.json";

const num = z.union([z.string(), z.number()]).optional();
const named = z.object({ name: z.string().optional() }).passthrough().optional();

const tmEvent = z
  .object({
    id: z.string(),
    name: z.string(),
    url: z.string().optional(),
    images: z
      .array(z.object({ url: z.string(), ratio: z.string().optional(), width: z.number().optional() }).passthrough())
      .optional(),
    dates: z
      .object({
        start: z.object({ localDate: z.string().optional(), dateTime: z.string().optional() }).passthrough().optional(),
      })
      .passthrough()
      .optional(),
    classifications: z
      .array(z.object({ segment: named, genre: named, subGenre: named }).passthrough())
      .optional(),
    priceRanges: z.array(z.object({ min: z.number().optional(), currency: z.string().optional() }).passthrough()).optional(),
    _embedded: z
      .object({
        venues: z
          .array(
            z
              .object({
                name: z.string().optional(),
                city: named,
                location: z.object({ latitude: num, longitude: num }).passthrough().optional(),
              })
              .passthrough(),
          )
          .optional(),
      })
      .passthrough()
      .optional(),
  })
  .passthrough();

const tmResponse = z
  .object({
    _embedded: z.object({ events: z.array(z.unknown()).optional() }).passthrough().optional(),
    page: z.object({ totalPages: z.number().optional() }).passthrough().optional(),
  })
  .passthrough();

const tmAttraction = z
  .object({
    id: z.string(),
    name: z.string(),
    images: z
      .array(z.object({ url: z.string(), ratio: z.string().optional(), width: z.number().optional() }).passthrough())
      .optional(),
  })
  .passthrough();

const tmAttractionsResponse = z
  .object({ _embedded: z.object({ attractions: z.array(z.unknown()).optional() }).passthrough().optional() })
  .passthrough();

function toNum(v: string | number | undefined): number | null {
  if (v === undefined || v === "") return null;
  const n = typeof v === "number" ? v : Number(v);
  return Number.isFinite(n) ? n : null;
}

export function normalizeTicketmasterResponse(json: unknown): ExternalEvent[] {
  const parsed = tmResponse.safeParse(json);
  if (!parsed.success) return [];
  const out: ExternalEvent[] = [];
  const seen = new Set<string>();
  for (const raw of parsed.data._embedded?.events ?? []) {
    const r = tmEvent.safeParse(raw);
    if (!r.success) continue;
    const e = r.data;
    if (seen.has(e.id)) continue;
    const venue = e._embedded?.venues?.[0];
    const lat = toNum(venue?.location?.latitude);
    const lng = toNum(venue?.location?.longitude);
    if (lat === null || lng === null || Math.abs(lat) > 90 || Math.abs(lng) > 180) continue;

    const start = e.dates?.start;
    let startsAt: string;
    let allDay = false;
    let localDate: string;
    if (start?.dateTime && !Number.isNaN(Date.parse(start.dateTime))) {
      startsAt = start.dateTime;
      localDate = localDateKey(start.dateTime);
    } else if (start?.localDate && /^\d{4}-\d{2}-\d{2}$/.test(start.localDate)) {
      localDate = start.localDate;
      startsAt = romeMidnightIso(localDate);
      allDay = true;
    } else continue;

    const images = [...(e.images ?? [])].sort((a, b) => (b.width ?? 0) - (a.width ?? 0));
    const image = images.find((i) => i.ratio === "16_9") ?? images[0];
    const c = e.classifications?.[0];
    const price = e.priceRanges?.[0];

    seen.add(e.id);
    out.push({
      id: e.id,
      source: "ticketmaster",
      title: e.name,
      startsAt,
      allDay,
      localDate,
      venueName: venue?.name ?? null,
      city: venue?.city?.name ?? null,
      lat,
      lng,
      url: e.url ?? null,
      imageUrl: image?.url ?? null,
      topicKeys: topicKeysFromClassification(c?.segment?.name, c?.genre?.name, c?.subGenre?.name),
      priceMin: price?.min ?? null,
      currency: price?.currency ?? null,
    });
  }
  return out;
}

export function normalizeAttractionsResponse(json: unknown, category?: FollowCategory): AttractionHit[] {
  const parsed = tmAttractionsResponse.safeParse(json);
  if (!parsed.success) return [];
  const out: AttractionHit[] = [];
  const seen = new Set<string>();
  const kind = category ? defaultKindFor(category) : "other";
  for (const raw of parsed.data._embedded?.attractions ?? []) {
    const r = tmAttraction.safeParse(raw);
    if (!r.success) continue;
    const a = r.data;
    const name = a.name.trim();
    if (!name || seen.has(a.id)) continue;
    seen.add(a.id);
    const images = [...(a.images ?? [])].sort((x, y) => (x.width ?? 0) - (y.width ?? 0));
    // immagine piccola ma non minuscola: basta per un'anteprima
    const image = images.find((i) => (i.width ?? 0) >= 100) ?? images[0];
    out.push({ id: a.id, name, imageUrl: safeImageUrl(image?.url), subtitle: null, kind, source: "ticketmaster" });
  }
  return out;
}

export function createTicketmasterProvider(apiKey: string | undefined, fetchImpl: typeof fetch = fetch): EventProvider {
  return {
    name: "ticketmaster",
    async search(q: EventQuery): Promise<ProviderResult> {
      if (!apiKey) return { events: [], warning: "missing_api_key" };
      const events = new Map<string, ExternalEvent>();
      try {
        for (let page = 0; page < 2; page++) {
          const params = new URLSearchParams({
            apikey: apiKey,
            latlong: `${q.lat.toFixed(2)},${q.lng.toFixed(2)}`,
            radius: String(Math.ceil(q.radiusKm)),
            unit: "km",
            startDateTime: `${localDateKey(q.from)}T00:00:00Z`,
            endDateTime: `${localDateKey(q.to)}T23:59:59Z`,
            size: "200",
            sort: "date,asc",
            locale: "*",
            page: String(page),
          });
          const segs = segmentIdsFor(q.topicKeys);
          if (segs.length) params.set("segmentId", segs.join(","));
          const res = await fetchImpl(`${BASE}?${params}`, { next: { revalidate: 3600 } } as RequestInit);
          if (res.status === 429) return { events: [...events.values()], warning: "rate_limited" };
          if (!res.ok) throw new Error(`Ticketmaster HTTP ${res.status}`);
          const json: unknown = await res.json();
          const parsed = tmResponse.parse(json);
          for (const e of normalizeTicketmasterResponse(json)) if (!events.has(e.id)) events.set(e.id, e);
          const total = parsed.page?.totalPages ?? 1;
          if (page + 1 >= total) break;
        }
        return { events: [...events.values()] };
      } catch (err) {
        console.warn("[orbit] ticketmaster provider_error:", err instanceof Error ? err.message : err);
        return { events: [...events.values()], warning: "provider_error" };
      }
    },
    async searchAttractions(q: AttractionQuery): Promise<AttractionHit[]> {
      if (!apiKey) return [];
      try {
        const params = new URLSearchParams({
          apikey: apiKey,
          keyword: q.keyword,
          segmentId: TM_SEGMENTS[q.category],
          size: "8",
          locale: "*",
        });
        const res = await fetchImpl(`${ATTRACTIONS_BASE}?${params}`, { next: { revalidate: 3600 } } as RequestInit);
        if (!res.ok) throw new Error(`Ticketmaster HTTP ${res.status}`);
        return normalizeAttractionsResponse(await res.json(), q.category).slice(0, 8);
      } catch (err) {
        console.warn("[orbit] ticketmaster attractions error:", err instanceof Error ? err.message : err);
        return [];
      }
    },
    async searchByAttraction(q: AttractionEventQuery): Promise<ProviderResult> {
      if (!apiKey) return { events: [], warning: "missing_api_key" };
      try {
        const params = new URLSearchParams({
          apikey: apiKey,
          latlong: `${q.lat.toFixed(2)},${q.lng.toFixed(2)}`,
          radius: String(Math.ceil(q.radiusKm)),
          unit: "km",
          startDateTime: `${localDateKey(q.from)}T00:00:00Z`,
          endDateTime: `${localDateKey(q.to)}T23:59:59Z`,
          size: "50",
          sort: "date,asc",
          locale: "*",
        });
        if (q.attractionId) params.set("attractionId", q.attractionId);
        else params.set("keyword", q.keyword);
        const res = await fetchImpl(`${BASE}?${params}`, { next: { revalidate: 3600 } } as RequestInit);
        if (res.status === 429) return { events: [], warning: "rate_limited" };
        if (!res.ok) throw new Error(`Ticketmaster HTTP ${res.status}`);
        const json: unknown = await res.json();
        tmResponse.parse(json);
        return { events: normalizeTicketmasterResponse(json) };
      } catch (err) {
        console.warn("[orbit] ticketmaster provider_error:", err instanceof Error ? err.message : err);
        return { events: [], warning: "provider_error" };
      }
    },
  };
}
