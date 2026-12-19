import { describe, expect, it } from "vitest";
import type { Follow } from "@/lib/contracts";
import type { EventProvider, ExternalEvent } from "@/lib/events/types";
import { buildAlertItems, collectAlertItems, worstWarning } from "./alerts";

const home = { lat: 45.4642, lng: 9.19, radiusKm: 50 };
const now = new Date("2026-12-18T10:00:00Z");
const follow = (id: string, name = id): Follow => ({ id, category: "music", name, externalId: null, imageUrl: null, subtitle: null, kind: "artist", createdAt: "2026-01-01T00:00:00Z" });

// ~1 grado di latitudine = 111 km
const ev = (id: string, startsAt: string, northKm = 10, extra: Partial<ExternalEvent> = {}): ExternalEvent => ({
  id,
  source: "fixture",
  title: `T ${id}`,
  startsAt,
  allDay: false,
  localDate: startsAt.slice(0, 10),
  venueName: "Sala",
  city: "Milano",
  lat: home.lat + northKm / 111.32,
  lng: home.lng,
  url: null,
  imageUrl: null,
  topicKeys: ["music"],
  priceMin: null,
  currency: null,
  ...extra,
});

describe("buildAlertItems", () => {
  const f = follow("f1");
  it("filtra per raggio e arrotonda la distanza", () => {
    const items = buildAlertItems({ results: [{ follow: f, events: [ev("near", "2027-01-10T20:00:00Z", 10.4), ev("far", "2027-01-11T20:00:00Z", 80)] }], home, now });
    expect(items.map((i) => i.alert.id)).toEqual(["fixture:near"]);
    expect(items[0].alert).toMatchObject({ followId: "f1", followName: "f1", category: "music", distanceKm: 10, eventTitle: "T near" });
  });
  it("esclude gli avvisi già gestiti", () => {
    const events = [ev("a", "2027-01-10T20:00:00Z"), ev("b", "2027-01-11T20:00:00Z")];
    const items = buildAlertItems({ results: [{ follow: f, events }], home, now, handledIds: new Set(["fixture:a"]) });
    expect(items.map((i) => i.alert.id)).toEqual(["fixture:b"]);
  });
  it("ordina per data, deduplica tra segui e scarta gli eventi passati", () => {
    const shared = ev("s", "2027-01-20T20:00:00Z");
    const items = buildAlertItems({
      results: [
        { follow: f, events: [ev("late", "2027-03-01T20:00:00Z"), shared, ev("past", "2026-12-17T20:00:00Z")] },
        { follow: follow("f2"), events: [shared, ev("early", "2027-01-05T20:00:00Z")] },
      ],
      home,
      now,
    });
    expect(items.map((i) => i.alert.id)).toEqual(["fixture:early", "fixture:s", "fixture:late"]);
    expect(items[1].alert.followId).toBe("f1");
  });
  it("tiene gli eventi di oggi tutto il giorno e al massimo 20 avvisi", () => {
    const today = ev("today", "2026-12-18T00:00:00+01:00", 5, { allDay: true, localDate: "2026-12-18" });
    const many = Array.from({ length: 30 }, (_, i) => ev(`e${String(i).padStart(2, "0")}`, `2027-02-${String((i % 28) + 1).padStart(2, "0")}T20:00:00Z`));
    const items = buildAlertItems({ results: [{ follow: f, events: [today, ...many] }], home, now });
    expect(items).toHaveLength(20);
    expect(items[0].alert.id).toBe("fixture:today");
    const dates = items.map((i) => Date.parse(i.alert.startsAt));
    expect(dates).toEqual([...dates].sort((a, b) => a - b));
  });
});

describe("collectAlertItems", () => {
  const makeProvider = (impl: EventProvider["searchByAttraction"]): EventProvider => ({
    name: "fixture",
    search: async () => ({ events: [] }),
    searchAttractions: async () => [],
    searchByAttraction: impl,
  });

  it("interroga ogni segui con al massimo 3 richieste in parallelo e raccoglie il peggior avviso", async () => {
    let running = 0;
    let peak = 0;
    const seen: string[] = [];
    const provider = makeProvider(async (q) => {
      running++;
      peak = Math.max(peak, running);
      await new Promise((r) => setTimeout(r, 5));
      running--;
      seen.push(q.keyword);
      const warning = q.keyword === "n1" ? ("rate_limited" as const) : q.keyword === "n4" ? ("provider_error" as const) : undefined;
      return { events: [ev(`ev-${q.keyword}`, "2027-01-10T20:00:00Z")], ...(warning ? { warning } : {}) };
    });
    const follows = Array.from({ length: 8 }, (_, i) => follow(`f${i}`, `n${i}`));
    const r = await collectAlertItems({ provider, home, follows, now });
    expect(peak).toBeLessThanOrEqual(3);
    expect(seen).toHaveLength(8);
    expect(r.items).toHaveLength(8);
    expect(r.warning).toBe("provider_error");
  });
  it("limita a 30 segui e sopravvive agli errori del provider", async () => {
    let calls = 0;
    const provider = makeProvider(async () => {
      calls++;
      throw new Error("boom");
    });
    const follows = Array.from({ length: 35 }, (_, i) => follow(`f${i}`));
    const r = await collectAlertItems({ provider, home, follows, now });
    expect(calls).toBe(30);
    expect(r).toEqual({ items: [], warning: "provider_error" });
  });
});

describe("worstWarning", () => {
  it("sceglie il più grave", () => {
    expect(worstWarning(undefined, undefined)).toBeUndefined();
    expect(worstWarning("rate_limited", "missing_api_key")).toBe("missing_api_key");
    expect(worstWarning("provider_error", "rate_limited")).toBe("provider_error");
  });
});
