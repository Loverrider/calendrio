import { describe, expect, it, vi } from "vitest";
import { haversineKm } from "@/lib/ranking";
import fixture from "./__fixtures__/tm-events.json";
import { createFixtureProvider } from "./fixture";
import { createTicketmasterProvider, normalizeAttractionsResponse } from "./ticketmaster";

const ok = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const asFetch = (f: unknown) => f as unknown as typeof fetch;

const attractions = {
  _embedded: {
    attractions: [
      { id: "A1", name: " Band Uno ", images: [{ url: "https://s1.ticketm.net/big.jpg", width: 1000 }, { url: "https://s1.ticketm.net/small.jpg", width: 200 }, { url: "https://s1.ticketm.net/tiny.jpg", width: 40 }] },
      { id: "A1", name: "Duplicato" },
      { id: "A2", name: "Band Due" },
      { nope: true },
    ],
  },
};

describe("normalizeAttractionsResponse", () => {
  it("normalizza, deduplica e sceglie un'anteprima piccola", () => {
    expect(normalizeAttractionsResponse(attractions)).toEqual([
      { id: "A1", name: "Band Uno", imageUrl: "https://s1.ticketm.net/small.jpg", subtitle: null, kind: "other", source: "ticketmaster" },
      { id: "A2", name: "Band Due", imageUrl: null, subtitle: null, kind: "other", source: "ticketmaster" },
    ]);
  });
  it("il tipo dipende dalla categoria e le immagini fuori dai host consentiti sono scartate", () => {
    expect(normalizeAttractionsResponse(attractions, "music").map((h) => h.kind)).toEqual(["artist", "artist"]);
    expect(normalizeAttractionsResponse(attractions, "sport")[0].kind).toBe("team");
    expect(normalizeAttractionsResponse(attractions, "film")[0].kind).toBe("other");
    const evil = { _embedded: { attractions: [{ id: "E", name: "Evil", images: [{ url: "https://evil.example/x.png", width: 200 }] }] } };
    expect(normalizeAttractionsResponse(evil)[0].imageUrl).toBeNull();
  });
  it("tollera risposte vuote o invalide", () => {
    expect(normalizeAttractionsResponse({})).toEqual([]);
    expect(normalizeAttractionsResponse("garbage")).toEqual([]);
  });
});

describe("ticketmaster searchAttractions", () => {
  it("senza chiave non chiama la rete", async () => {
    const f = vi.fn();
    expect(await createTicketmasterProvider(undefined, asFetch(f)).searchAttractions({ keyword: "x", category: "music" })).toEqual([]);
    expect(f).not.toHaveBeenCalled();
  });
  it("costruisce l'URL atteso", async () => {
    const f = vi.fn(async () => ok(attractions));
    const r = await createTicketmasterProvider("KEY", asFetch(f)).searchAttractions({ keyword: "band", category: "sport" });
    expect(r).toHaveLength(2);
    const [url, init] = f.mock.calls[0] as unknown as [string, { next: { revalidate: number } }];
    const u = new URL(url);
    expect(u.origin + u.pathname).toBe("https://app.ticketmaster.com/discovery/v2/attractions.json");
    expect(u.searchParams.get("keyword")).toBe("band");
    expect(u.searchParams.get("segmentId")).toBe("KZFzniwnSyZfZ7v7nE");
    expect(u.searchParams.get("size")).toBe("8");
    expect(u.searchParams.get("locale")).toBe("*");
    expect(init.next.revalidate).toBe(3600);
  });
  it("errori di rete o HTTP -> lista vuota", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    expect(await createTicketmasterProvider("k", asFetch(vi.fn(async () => ok({}, 500)))).searchAttractions({ keyword: "x", category: "music" })).toEqual([]);
    expect(await createTicketmasterProvider("k", asFetch(vi.fn(async () => { throw new Error("net"); }))).searchAttractions({ keyword: "x", category: "music" })).toEqual([]);
  });
});

describe("ticketmaster searchByAttraction", () => {
  const q = { attractionId: "A1", keyword: "Band Uno", lat: 45.4642, lng: 9.19, radiusKm: 49.2, from: new Date("2026-12-19T00:00:00Z"), to: new Date("2027-06-17T00:00:00Z") };
  it("usa attractionId quando presente", async () => {
    const f = vi.fn(async () => ok(fixture));
    const r = await createTicketmasterProvider("KEY", asFetch(f)).searchByAttraction(q);
    expect(r.events).toHaveLength(3);
    const u = new URL((f.mock.calls[0] as unknown as [string])[0]);
    expect(u.origin + u.pathname).toBe("https://app.ticketmaster.com/discovery/v2/events.json");
    expect(u.searchParams.get("attractionId")).toBe("A1");
    expect(u.searchParams.has("keyword")).toBe(false);
    expect(u.searchParams.get("latlong")).toBe("45.46,9.19");
    expect(u.searchParams.get("radius")).toBe("50");
    expect(u.searchParams.get("unit")).toBe("km");
    expect(u.searchParams.get("startDateTime")).toBe("2026-12-19T00:00:00Z");
    expect(u.searchParams.get("endDateTime")).toBe("2027-06-17T23:59:59Z");
    expect(u.searchParams.get("size")).toBe("50");
    expect(u.searchParams.get("sort")).toBe("date,asc");
  });
  it("ripiega sulla parola chiave senza id", async () => {
    const f = vi.fn(async () => ok(fixture));
    await createTicketmasterProvider("KEY", asFetch(f)).searchByAttraction({ ...q, attractionId: null });
    const u = new URL((f.mock.calls[0] as unknown as [string])[0]);
    expect(u.searchParams.get("keyword")).toBe("Band Uno");
    expect(u.searchParams.has("attractionId")).toBe(false);
  });
  it("avvisi: chiave mancante, 429, altri errori", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    expect(await createTicketmasterProvider(undefined, asFetch(vi.fn())).searchByAttraction(q)).toEqual({ events: [], warning: "missing_api_key" });
    expect(await createTicketmasterProvider("k", asFetch(vi.fn(async () => ok({}, 429)))).searchByAttraction(q)).toEqual({ events: [], warning: "rate_limited" });
    expect((await createTicketmasterProvider("k", asFetch(vi.fn(async () => ok({}, 500)))).searchByAttraction(q)).warning).toBe("provider_error");
    expect((await createTicketmasterProvider("k", asFetch(vi.fn(async () => new Response("no", { status: 200 })))).searchByAttraction(q)).warning).toBe("provider_error");
  });
  it("non scrive mai la chiave nei log", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    await createTicketmasterProvider("SECRETKEY", asFetch(vi.fn(async () => ok({}, 500)))).searchByAttraction(q);
    expect(JSON.stringify(warn.mock.calls)).not.toContain("SECRETKEY");
  });
});

describe("fixture: attrazioni", () => {
  const p = createFixtureProvider();
  const from = new Date("2026-12-16T00:00:00Z");
  const q = { attractionId: null, keyword: "Marta Venti", lat: 45.4642, lng: 9.19, radiusKm: 50, from, to: new Date("2027-06-14T00:00:00Z") };

  it("searchAttractions filtra per parola chiave e categoria", async () => {
    const hits = await p.searchAttractions({ keyword: "venti", category: "music" });
    expect(hits).toEqual([
      { id: "fx-attr-marta-venti", name: "Marta Venti", imageUrl: null, subtitle: "Artista · demo", kind: "artist", source: "fixture" },
    ]);
    expect((await p.searchAttractions({ keyword: "ac nav", category: "sport" }))[0].name).toBe("AC Navigli");
    expect((await p.searchAttractions({ keyword: "ac nav", category: "music" }))).toEqual([
      { id: null, name: "ac nav", imageUrl: null, subtitle: null, kind: "artist", source: "fixture" },
    ]);
  });
  it("searchAttractions ritorna al massimo 8 risultati", async () => {
    expect((await p.searchAttractions({ keyword: "a", category: "music" })).length).toBeLessThanOrEqual(8);
  });
  it("searchByAttraction è deterministico", async () => {
    expect(await p.searchByAttraction(q)).toEqual(await p.searchByAttraction(q));
  });
  it.each([["Marta Venti", "music", "dal vivo"], ["AC Navigli", "sport", "in campo"], ["Compagnia del Molo", "arts", "in scena"], ["Rassegna Corti di Brera", "film", ""], ["Nome Mai Visto", "music", "dal vivo"]] as const)(
    "%s: 1-2 eventi entro 0.3 x raggio e tra +5 e +60 giorni",
    async (name, category, suffix) => {
      const { events } = await p.searchByAttraction({ ...q, keyword: name, category });
      expect(events.length).toBeGreaterThanOrEqual(1);
      expect(events.length).toBeLessThanOrEqual(2);
      expect(new Set(events.map((e) => e.id)).size).toBe(events.length);
      for (const e of events) {
        expect(haversineKm(q.lat, q.lng, e.lat, e.lng)).toBeLessThanOrEqual(0.3 * q.radiusKm + 0.01);
        const days = (Date.parse(e.startsAt) - from.getTime()) / 86_400_000;
        expect(days).toBeGreaterThanOrEqual(4.5);
        expect(days).toBeLessThanOrEqual(61);
        expect(e.topicKeys).toEqual([category]);
        expect(e.title).toBe(suffix ? `${name} ${suffix}` : name);
        expect(e.source).toBe("fixture");
      }
    },
  );
  it("raggio piccolo: resta entro 0.3 x raggio", async () => {
    const { events } = await p.searchByAttraction({ ...q, radiusKm: 5 });
    for (const e of events) expect(haversineKm(q.lat, q.lng, e.lat, e.lng)).toBeLessThanOrEqual(1.51);
  });
});
