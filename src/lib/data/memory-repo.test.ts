import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import { createMemoryRepo, resetMemoryRepo } from "./memory-repo";

const base = { notes: null, allDay: false, location: null, color: null, source: null, sourceExternalId: null };

describe("memory repo", () => {
  beforeEach(() => {
    process.env.ORBIT_MOCK_DATA_DIR = fs.mkdtempSync(path.join(os.tmpdir(), "orbit-"));
    resetMemoryRepo();
  });

  it("onboarding imposta onboardedAt e sostituisce gli interessi", async () => {
    const r = createMemoryRepo();
    expect((await r.getProfile())?.onboardedAt).toBeNull();
    const p = { homeLat: 45, homeLng: 9, homeLabel: "Milano", radiusKm: 80 };
    await r.saveOnboarding({ ...p, interests: ["music.rock", "sport"] });
    const first = await r.getProfile();
    expect(first?.onboardedAt).not.toBeNull();
    await r.saveOnboarding({ ...p, interests: ["arts"] });
    const second = await r.getProfile();
    expect(second?.interests).toEqual(["arts"]);
    expect(second?.onboardedAt).toBe(first?.onboardedAt);
  });

  it("CRUD eventi e filtro per sovrapposizione", async () => {
    const r = createMemoryRepo();
    const a = await r.createEvent({ ...base, title: "A", startsAt: "2026-01-01T10:00:00Z", endsAt: "2026-01-01T11:00:00Z" });
    await r.createEvent({ ...base, title: "B", startsAt: "2026-01-05T10:00:00Z", endsAt: "2026-01-05T11:00:00Z" });
    expect((await r.listEvents("2026-01-01T10:30:00Z", "2026-01-02T00:00:00Z")).map((e) => e.title)).toEqual(["A"]);
    expect(await r.listEvents("2026-01-02T00:00:00Z", "2026-01-03T00:00:00Z")).toHaveLength(0);
    expect((await r.updateEvent(a.id, { title: "A2" })).title).toBe("A2");
    await r.deleteEvent(a.id);
    expect(await r.listEvents("2025-12-01T00:00:00Z", "2026-02-01T00:00:00Z")).toHaveLength(1);
  });

  it("feedback upsert, ordine e reset", async () => {
    const r = createMemoryRepo();
    await r.addFeedback({ source: "tm", externalId: "1", action: "dismissed", topicKey: "music" });
    await new Promise((res) => setTimeout(res, 5));
    await r.addFeedback({ source: "tm", externalId: "2", action: "accepted", topicKey: null });
    await new Promise((res) => setTimeout(res, 5));
    await r.addFeedback({ source: "tm", externalId: "3", action: "dismissed", topicKey: null });
    await r.addFeedback({ source: "tm", externalId: "2", action: "dismissed", topicKey: null });
    const list = await r.listFeedback();
    expect(list).toHaveLength(3);
    expect(list[0].externalId).toBe("2");
    await r.addFeedback({ source: "tm", externalId: "2", action: "accepted", topicKey: null });
    await r.resetFeedback();
    expect((await r.listFeedback()).map((f) => f.externalId)).toEqual(["2"]);
  });
});
