import { describe, expect, it } from "vitest";
import { haversineKm } from "@/lib/ranking";
import { allTopicKeys, getTopic } from "@/lib/topics";
import { createFixtureProvider } from "./fixture";

const q = { lat: 45.4642, lng: 9.19, radiusKm: 50, from: new Date("2026-12-16T00:00:00Z"), to: new Date("2026-12-29T00:00:00Z"), topicKeys: [] as string[] };

describe("fixture provider", () => {
  it("is deterministic", async () => {
    const p = createFixtureProvider();
    expect(await p.search(q)).toEqual(await p.search(q));
  });
  it("3 events per day, within 2km..0.9*radius, evening start, ids unique", async () => {
    const { events } = await createFixtureProvider().search(q);
    expect(events).toHaveLength(14 * 3);
    expect(new Set(events.map((e) => e.id)).size).toBe(events.length);
    for (const e of events) {
      const d = haversineKm(q.lat, q.lng, e.lat, e.lng);
      expect(d).toBeGreaterThan(1.9);
      expect(d).toBeLessThanOrEqual(45.1);
      const hour = Number(new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Rome", hour: "2-digit", hourCycle: "h23" }).format(new Date(e.startsAt)));
      expect(hour).toBeGreaterThanOrEqual(18);
      expect(hour).toBeLessThanOrEqual(22);
    }
  });
  it("covers all leaf topics over time", async () => {
    const { events } = await createFixtureProvider().search({ ...q, to: new Date("2027-01-31T00:00:00Z") });
    const leaves = allTopicKeys().filter((k) => !getTopic(k)?.children);
    const seen = new Set(events.flatMap((e) => e.topicKeys));
    for (const l of leaves) expect(seen.has(l)).toBe(true);
  });
  it("filters by root or child topic", async () => {
    const { events } = await createFixtureProvider().search({ ...q, to: new Date("2027-01-31T00:00:00Z"), topicKeys: ["music.techno", "sport"] });
    expect(events.length).toBeGreaterThan(0);
    for (const e of events) expect(e.topicKeys.some((k) => k === "music.techno" || k === "sport" || k.startsWith("sport."))).toBe(true);
    expect(events.some((e) => e.topicKeys.includes("music.techno"))).toBe(true);
  });
});
