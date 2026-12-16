import { describe, expect, it, vi } from "vitest";
import fixture from "./__fixtures__/tm-events.json";
import { createTicketmasterProvider, normalizeTicketmasterResponse } from "./ticketmaster";

const q = { lat: 45.4642, lng: 9.19, radiusKm: 49.2, from: new Date("2026-12-19T00:00:00Z"), to: new Date("2026-12-25T00:00:00Z"), topicKeys: ["music.techno", "sport"] };
const ok = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("normalizeTicketmasterResponse", () => {
  const events = normalizeTicketmasterResponse(fixture);
  it("skips events without valid coordinates", () => {
    expect(events.map((e) => e.id)).toEqual(["tm-techno-1", "tm-soccer-1", "tm-dateonly-1"]);
  });
  it("normalizes the techno event", () => {
    const e = events[0];
    expect(e).toMatchObject({
      source: "ticketmaster", title: "Berlin Techno Night", startsAt: "2026-12-19T22:00:00Z", allDay: false,
      localDate: "2026-12-19", venueName: "Fabrique", city: "Milano", lat: 45.4325, lng: 9.2386,
      imageUrl: "https://img.example/a_16_9_big.jpg", priceMin: 25.5, currency: "EUR",
    });
    expect(e.topicKeys).toEqual(expect.arrayContaining(["music", "music.techno"]));
  });
  it("localDate follows Europe/Rome for late events", () => {
    const [e] = normalizeTicketmasterResponse({ _embedded: { events: [{ ...fixture._embedded.events[0], id: "late", dates: { start: { dateTime: "2026-12-19T23:30:00Z" } } }] } });
    expect(e.localDate).toBe("2026-12-20");
  });
  it("soccer maps to sport.calcio and falls back to widest image", () => {
    expect(events[1].topicKeys).toEqual(expect.arrayContaining(["sport", "sport.calcio"]));
    expect(events[1].imageUrl).toBe("https://img.example/s.jpg");
    expect(events[1].priceMin).toBeNull();
  });
  it("date-only event is allDay at Rome midnight", () => {
    expect(events[2]).toMatchObject({ allDay: true, localDate: "2026-12-22", startsAt: "2026-12-22T00:00:00+01:00", imageUrl: null, url: null });
  });
  it("dedupes and tolerates garbage", () => {
    const dup = { _embedded: { events: [fixture._embedded.events[0], fixture._embedded.events[0], { nope: 1 }] } };
    expect(normalizeTicketmasterResponse(dup)).toHaveLength(1);
    expect(normalizeTicketmasterResponse("garbage")).toEqual([]);
  });
});

describe("createTicketmasterProvider", () => {
  it("missing key", async () => {
    const f = vi.fn();
    expect(await createTicketmasterProvider(undefined, f as unknown as typeof fetch).search(q)).toEqual({ events: [], warning: "missing_api_key" });
    expect(f).not.toHaveBeenCalled();
  });
  it("429 -> rate_limited", async () => {
    const f = vi.fn(async () => ok({}, 429));
    const r = await createTicketmasterProvider("k", f as unknown as typeof fetch).search(q);
    expect(r).toEqual({ events: [], warning: "rate_limited" });
  });
  it("malformed JSON and network errors -> provider_error", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    const bad = vi.fn(async () => new Response("not json", { status: 200 }));
    expect((await createTicketmasterProvider("k", bad as unknown as typeof fetch).search(q)).warning).toBe("provider_error");
    const boom = vi.fn(async () => {
      throw new Error("net");
    });
    expect((await createTicketmasterProvider("k", boom as unknown as typeof fetch).search(q)).warning).toBe("provider_error");
    const s500 = vi.fn(async () => ok({}, 500));
    expect((await createTicketmasterProvider("k", s500 as unknown as typeof fetch).search(q)).warning).toBe("provider_error");
  });
  it("builds the expected URL and returns events", async () => {
    const f = vi.fn(async () => ok(fixture));
    const r = await createTicketmasterProvider("KEY", f as unknown as typeof fetch).search(q);
    expect(r.warning).toBeUndefined();
    expect(r.events).toHaveLength(3);
    expect(f).toHaveBeenCalledTimes(1);
    const [url, init] = f.mock.calls[0] as unknown as [string, { next: { revalidate: number } }];
    const u = new URL(url);
    expect(u.origin + u.pathname).toBe("https://app.ticketmaster.com/discovery/v2/events.json");
    expect(u.searchParams.get("apikey")).toBe("KEY");
    expect(u.searchParams.get("latlong")).toBe("45.46,9.19");
    expect(u.searchParams.get("radius")).toBe("50");
    expect(u.searchParams.get("unit")).toBe("km");
    expect(u.searchParams.get("startDateTime")).toBe("2026-12-19T00:00:00Z");
    expect(u.searchParams.get("endDateTime")).toBe("2026-12-25T23:59:59Z");
    expect(u.searchParams.get("segmentId")).toBe("KZFzniwnSyZfZ7v7nJ,KZFzniwnSyZfZ7v7nE");
    expect(u.searchParams.get("size")).toBe("200");
    expect(u.searchParams.get("sort")).toBe("date,asc");
    expect(init.next.revalidate).toBe(3600);
  });
  it("omits segmentId when no topics and fetches a second page when available", async () => {
    const f = vi
      .fn()
      .mockResolvedValueOnce(ok({ ...fixture, page: { totalPages: 3 } }))
      .mockResolvedValueOnce(ok({ _embedded: { events: [{ ...fixture._embedded.events[1], id: "p2" }] }, page: { totalPages: 3 } }));
    const r = await createTicketmasterProvider("k", f as unknown as typeof fetch).search({ ...q, topicKeys: [] });
    expect(f).toHaveBeenCalledTimes(2);
    expect(new URL(f.mock.calls[0][0]).searchParams.has("segmentId")).toBe(false);
    expect(new URL(f.mock.calls[1][0]).searchParams.get("page")).toBe("1");
    expect(r.events.map((e) => e.id)).toContain("p2");
  });
});
