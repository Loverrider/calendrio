import { describe, expect, it } from "vitest";
import type { ExternalEvent } from "@/lib/events/types";
import type { Feedback, PersonalEvent, Profile } from "@/lib/data/types";
import { computeDensity, haversineKm, rankSuggestions, topicMultipliers } from "./ranking";

const now = new Date("2026-12-16T10:00:00Z");
const daysAgo = (n: number) => new Date(now.getTime() - n * 86_400_000).toISOString();
const fb = (action: Feedback["action"], ago = 1, topicKey: string | null = null, i: string | number = Math.random()): Feedback => ({
  source: "fixture", externalId: `x${i}`, action, topicKey, createdAt: daysAgo(ago),
});
const many = (nDis: number, nAcc: number, ago = 1) => [
  ...Array.from({ length: nDis }, (_, i) => fb("dismissed", ago + i * 0.01, null, `d${i}`)),
  ...Array.from({ length: nAcc }, (_, i) => fb("accepted", ago + i * 0.01, null, `a${i}`)),
];

const profile: Profile = { id: "u", displayName: null, firstName: null, lastName: null, birthDate: null, homeLat: 45.4642, homeLng: 9.19, homeLabel: "Milano", radiusKm: 50, onboardedAt: "2026-01-01T00:00:00Z", interests: ["music.techno", "sport"] };
let n = 0;
const ev = (o: Partial<ExternalEvent> = {}): ExternalEvent => ({
  id: `e${++n}`, source: "fixture", title: "T", startsAt: "2026-12-19T19:00:00Z", allDay: false, localDate: "2026-12-19",
  venueName: null, city: null, lat: 45.4642, lng: 9.19 + 0.15, url: null, imageUrl: null, topicKeys: ["music", "music.techno"],
  priceMin: null, currency: null, ...o,
});
const base = { profile, personalEvents: [] as PersonalEvent[], feedback: [] as Feedback[], now, fromKey: "2026-12-16", toKey: "2026-12-29" };
const flat = (r: ReturnType<typeof rankSuggestions>) => Object.values(r.days).flat();

describe("haversine", () => {
  it("Milano-Torino ~126km", () => {
    expect(Math.abs(haversineKm(45.4642, 9.19, 45.0703, 7.6869) - 126)).toBeLessThan(3);
  });
});

describe("computeDensity", () => {
  it("cold start", () => expect(computeDensity(many(4, 0), now).level).toBe("high"));
  it("thresholds", () => {
    expect(computeDensity(many(2, 8), now).level).toBe("high");
    expect(computeDensity(many(5, 5), now).level).toBe("normal");
    const low = computeDensity(many(7, 3), now);
    expect(low.level).toBe("low");
    expect(low.perDay).toBeCloseTo(1 / 3);
    expect(computeDensity(many(18, 2), now).level).toBe("paused");
  });
  it("old dismissals weigh less than fresh accepts", () => {
    const f = [...many(6, 0, 90), ...many(0, 6, 1)];
    const d = computeDensity(f, now);
    expect(d.dismissRate).toBeLessThan(0.1);
    expect(d.level).toBe("high");
  });
  it("accepts after paused lower the level", () => {
    const paused = many(18, 2, 5);
    expect(computeDensity(paused, now).level).toBe("paused");
    const after = computeDensity([...paused, ...Array.from({ length: 6 }, (_, i) => fb("accepted", 0.01 * i, null, `n${i}`))], now);
    expect(after.level).not.toBe("paused");
  });
});

describe("topicMultipliers", () => {
  it("lowers dismissed topics, bounded, raises with accepts", () => {
    const m = topicMultipliers([fb("dismissed", 0, "music.rock"), fb("dismissed", 0, "music.rock"), fb("accepted", 0, "sport.calcio")], now);
    expect(m["music.rock"]).toBeLessThan(0.75);
    expect(m["music"]).toBeLessThan(0.75);
    expect(m["sport.calcio"]).toBe(1);
    const heavy = topicMultipliers(Array.from({ length: 20 }, () => fb("dismissed", 0, "music.rock")), now);
    expect(heavy["music.rock"]).toBe(0.3);
  });
  it("ignores feedback older than 60 days", () => {
    expect(topicMultipliers([fb("dismissed", 70, "music.rock")], now)["music.rock"]).toBeUndefined();
  });
});

describe("rankSuggestions", () => {
  it("contains every day key", () => {
    const r = rankSuggestions({ ...base, events: [] });
    expect(Object.keys(r.days)).toHaveLength(14);
  });
  it("child match beats root-only", () => {
    const child = ev({ id: "child", topicKeys: ["sport", "sport.calcio"] });
    const rootOnly = ev({ id: "root", topicKeys: ["music", "music.rock"] });
    const r = rankSuggestions({ ...base, events: [child, rootOnly], profile: { ...profile, interests: ["music.techno", "sport.calcio"] } });
    const list = r.days["2026-12-19"];
    expect(list.map((s) => s.id)).toEqual(["child", "root"]);
    expect(list[0].score).toBeGreaterThan(list[1].score);
  });
  it("drops non-matching, out of radius, past, out of range", () => {
    const events = [
      ev({ id: "ok" }),
      ev({ id: "far", lng: 7.6869, lat: 45.0703 }),
      ev({ id: "nomatch", topicKeys: ["film"] }),
      ev({ id: "past", startsAt: "2026-12-16T08:00:00Z", localDate: "2026-12-16" }),
      ev({ id: "late", localDate: "2027-02-01", startsAt: "2027-02-01T19:00:00Z" }),
    ];
    expect(flat(rankSuggestions({ ...base, events })).map((s) => s.id)).toEqual(["ok"]);
  });
  it("excludes feedback and already-accepted", () => {
    const events = [ev({ id: "a" }), ev({ id: "b" }), ev({ id: "c" }), ev({ id: "d", source: "ticketmaster" })];
    const feedback = [{ ...fb("dismissed", 1), externalId: "a" }, { ...fb("accepted", 1), externalId: "b" }];
    const personalEvents: PersonalEvent[] = [{ id: "p", title: "x", notes: null, startsAt: "2026-12-30T10:00:00Z", endsAt: "2026-12-30T12:00:00Z", allDay: false, location: null, color: null, source: "fixture", sourceExternalId: "c" }];
    expect(flat(rankSuggestions({ ...base, events, feedback, personalEvents })).map((s) => s.id)).toEqual(["d"]);
  });
  it("freeDay and exact reason text", () => {
    const e = ev({ lng: 9.19 + 0.1523 * 1 });
    const free = flat(rankSuggestions({ ...base, events: [e] }))[0];
    expect(free.freeDay).toBe(true);
    expect(free.primaryTopic).toBe("music.techno");
    const dist = Math.round(free.distanceKm);
    expect(free.reason).toBe(`Techno / Elettronica · ${dist} km · sabato libero`);
    const busy: PersonalEvent = { id: "p", title: "x", notes: null, startsAt: "2026-12-19T09:00:00Z", endsAt: "2026-12-19T10:00:00Z", allDay: false, location: null, color: null, source: null, sourceExternalId: null };
    const b = flat(rankSuggestions({ ...base, events: [e], personalEvents: [busy] }))[0];
    expect(b.freeDay).toBe(false);
    expect(b.reason).toBe(`Techno / Elettronica · ${dist} km`);
    expect(b.score).toBeLessThan(free.score);
  });
  it("multi-day personal event blocks every overlapped day", () => {
    const trip: PersonalEvent = { id: "p", title: "x", notes: null, startsAt: "2026-12-18T09:00:00Z", endsAt: "2026-12-20T10:00:00Z", allDay: false, location: null, color: null, source: null, sourceExternalId: null };
    expect(flat(rankSuggestions({ ...base, events: [ev()], personalEvents: [trip] }))[0].freeDay).toBe(false);
  });
  it("<1 km label", () => {
    const s = flat(rankSuggestions({ ...base, events: [ev({ lng: 9.1901 })] }))[0];
    expect(s.reason).toContain("<1 km");
  });
  it("normal density gives one per day, high gives two", () => {
    const events = [ev({ id: "1" }), ev({ id: "2" }), ev({ id: "3" })];
    expect(rankSuggestions({ ...base, events }).days["2026-12-19"]).toHaveLength(2);
    expect(rankSuggestions({ ...base, events, feedback: many(5, 5) }).days["2026-12-19"]).toHaveLength(1);
  });
  it("low density never picks two days within 2 days", () => {
    const events = Array.from({ length: 14 }, (_, i) => {
      const d = new Date(Date.UTC(2026, 11, 16 + i)).toISOString().slice(0, 10);
      return ev({ id: `d${i}`, localDate: d, startsAt: `${d}T19:00:00Z`, lng: 9.19 + 0.01 * (i % 5) + 0.05 });
    });
    const r = rankSuggestions({ ...base, events, feedback: many(7, 3) });
    expect(r.density.level).toBe("low");
    const picked = Object.entries(r.days).filter(([, l]) => l.length).map(([k]) => Date.parse(k) / 86_400_000);
    expect(picked.length).toBeGreaterThan(0);
    for (let i = 0; i < picked.length; i++) for (let j = i + 1; j < picked.length; j++) expect(Math.abs(picked[i] - picked[j])).toBeGreaterThanOrEqual(3);
  });
  it("paused returns all empty with all keys", () => {
    const r = rankSuggestions({ ...base, events: [ev()], feedback: many(18, 2) });
    expect(r.density.level).toBe("paused");
    expect(Object.keys(r.days)).toHaveLength(14);
    expect(flat(r)).toHaveLength(0);
  });
  it("topic multiplier penalizes frequently dismissed topic", () => {
    const a = ev({ id: "a", topicKeys: ["sport", "sport.calcio"] });
    const b = ev({ id: "b", topicKeys: ["sport", "sport.basket"] });
    const feedback = [fb("dismissed", 1, "sport.calcio", 1), fb("dismissed", 1, "sport.calcio", 2), ...Array.from({ length: 8 }, (_, i) => fb("accepted", 1, "music.techno", 10 + i))];
    const r = rankSuggestions({ ...base, events: [a, b], feedback, profile: { ...profile, interests: ["sport.calcio", "sport.basket"] } });
    expect(r.days["2026-12-19"].map((s) => s.id)).toEqual(["b", "a"]);
  });
  it("deterministic tie-break by id", () => {
    const r = rankSuggestions({ ...base, events: [ev({ id: "z" }), ev({ id: "a" })] });
    expect(r.days["2026-12-19"].map((s) => s.id)).toEqual(["a", "z"]);
  });
});
