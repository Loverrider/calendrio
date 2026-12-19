import "server-only";
import type { AlertsResponse, ArtistAlert, Follow } from "@/lib/contracts";
import { addDaysKey, localDateKey } from "@/lib/dates";
import type { ExternalEvent, EventProvider, ProviderResult } from "@/lib/events/types";
import { haversineKm } from "@/lib/ranking";

export const MAX_FOLLOWS = 30;
export const MAX_ALERTS = 20;
const WINDOW_DAYS = 180;
const CONCURRENCY = 3;

type Warning = NonNullable<ProviderResult["warning"]>;
const WARNING_RANK: Record<Warning, number> = { rate_limited: 1, provider_error: 2, missing_api_key: 3 };

export const worstWarning = (a: Warning | undefined, b: Warning | undefined): Warning | undefined =>
  !a ? b : !b ? a : WARNING_RANK[b] > WARNING_RANK[a] ? b : a;

export interface AlertHome {
  lat: number;
  lng: number;
  radiusKm: number;
}

export interface AlertItem {
  alert: ArtistAlert;
  event: ExternalEvent;
}

/** Funzione pura: eventi di chi si segue -> avvisi entro il raggio, non ancora gestiti, ordinati per data. */
export function buildAlertItems(input: {
  results: { follow: Follow; events: ExternalEvent[] }[];
  home: AlertHome;
  handledIds?: ReadonlySet<string>;
  now: Date;
  limit?: number;
}): AlertItem[] {
  const { home, handledIds, now, limit = MAX_ALERTS } = input;
  const byId = new Map<string, AlertItem>();
  for (const { follow, events } of input.results) {
    for (const event of events) {
      const id = `${event.source}:${event.id}`;
      if (byId.has(id) || handledIds?.has(id)) continue;
      const startMs = Date.parse(event.startsAt);
      if (Number.isNaN(startMs)) continue;
      // gli eventi "tutto il giorno" di oggi restano validi: si confronta la data locale
      if (event.allDay ? event.localDate < localDateKey(now) : startMs < now.getTime()) continue;
      const distance = haversineKm(home.lat, home.lng, event.lat, event.lng);
      if (distance > home.radiusKm) continue;
      byId.set(id, {
        event,
        alert: {
          id,
          followId: follow.id,
          followName: follow.name,
          followImageUrl: follow.imageUrl,
          followKind: follow.kind,
          category: follow.category,
          eventTitle: event.title,
          startsAt: event.startsAt,
          allDay: event.allDay,
          localDate: event.localDate,
          venueName: event.venueName,
          city: event.city,
          url: event.url,
          imageUrl: event.imageUrl,
          distanceKm: Math.round(distance),
        },
      });
    }
  }
  return [...byId.values()]
    .sort((a, b) => Date.parse(a.alert.startsAt) - Date.parse(b.alert.startsAt) || a.alert.id.localeCompare(b.alert.id))
    .slice(0, limit);
}

async function mapLimit<T, R>(items: T[], limit: number, fn: (item: T) => Promise<R>): Promise<R[]> {
  const out: R[] = new Array(items.length);
  let next = 0;
  const worker = async () => {
    while (next < items.length) {
      const i = next++;
      out[i] = await fn(items[i]);
    }
  };
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return out;
}

/** Interroga il provider per ogni "segui" (max 30, 3 alla volta) e costruisce gli avvisi. */
export async function collectAlertItems(input: {
  provider: EventProvider;
  home: AlertHome;
  follows: Follow[];
  handledIds?: ReadonlySet<string>;
  now?: Date;
  limit?: number;
}): Promise<{ items: AlertItem[]; warning?: Warning }> {
  const now = input.now ?? new Date();
  const to = new Date(`${addDaysKey(localDateKey(now), WINDOW_DAYS)}T00:00:00Z`);
  const from = new Date(`${localDateKey(now)}T00:00:00Z`);
  let warning: Warning | undefined;
  const results = await mapLimit(input.follows.slice(0, MAX_FOLLOWS), CONCURRENCY, async (follow) => {
    try {
      const r = await input.provider.searchByAttraction({
        attractionId: follow.externalId,
        keyword: follow.name,
        category: follow.category,
        lat: input.home.lat,
        lng: input.home.lng,
        radiusKm: input.home.radiusKm,
        from,
        to,
      });
      warning = worstWarning(warning, r.warning);
      return { follow, events: r.events };
    } catch {
      warning = worstWarning(warning, "provider_error");
      return { follow, events: [] as ExternalEvent[] };
    }
  });
  const items = buildAlertItems({ results, home: input.home, handledIds: input.handledIds, now, limit: input.limit });
  return { items, ...(warning ? { warning } : {}) };
}

export async function computeAlerts(input: Parameters<typeof collectAlertItems>[0]): Promise<AlertsResponse> {
  const { items, warning } = await collectAlertItems(input);
  return { alerts: items.map((i) => i.alert), ...(warning ? { warning } : {}) };
}
