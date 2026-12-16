import { describe, expect, it } from "vitest";
import { buildEventInput, onboardingSchema } from "./schemas";

const base = { title: "  Cena  ", allDay: false, date: "2026-12-16", startTime: "20:00", endTime: "22:00" };

describe("buildEventInput", () => {
  it("converte e normalizza", () => {
    const r = buildEventInput(base);
    expect(r.ok).toBe(true);
    if (r.ok) {
      expect(r.value.title).toBe("Cena");
      expect(r.value.startsAt).toBe("2026-12-16T20:00:00+01:00");
      expect(r.value.endsAt).toBe("2026-12-16T22:00:00+01:00");
      expect(r.value.location).toBeNull();
    }
  });
  it("rifiuta titolo vuoto e fine prima dell'inizio", () => {
    expect(buildEventInput({ ...base, title: "   " }).ok).toBe(false);
    expect(buildEventInput({ ...base, endTime: "19:00" }).ok).toBe(false);
    expect(buildEventInput({ ...base, title: "x".repeat(201) }).ok).toBe(false);
    expect(buildEventInput({ ...base, date: "2026-13-45" }).ok).toBe(false);
  });
  it("tutto il giorno copre la giornata", () => {
    const r = buildEventInput({ title: "Festa", allDay: true, date: "2026-12-16" });
    expect(r.ok).toBe(true);
    if (r.ok) {
      expect(r.value.startsAt).toBe("2026-12-16T00:00:00+01:00");
      expect(r.value.endsAt).toBe("2026-12-16T22:59:59.000Z");
    }
  });
});

describe("onboardingSchema", () => {
  const ok = { interests: ["music", "music.techno"], homeLat: 45.46, homeLng: 9.19, homeLabel: "Milano", radiusKm: 50, displayName: "" };
  it("accetta input valido", () => {
    const r = onboardingSchema.safeParse(ok);
    expect(r.success).toBe(true);
    if (r.success) expect(r.data.displayName).toBeNull();
  });
  it("rifiuta input non valido", () => {
    expect(onboardingSchema.safeParse({ ...ok, interests: [] }).success).toBe(false);
    expect(onboardingSchema.safeParse({ ...ok, interests: ["boh"] }).success).toBe(false);
    expect(onboardingSchema.safeParse({ ...ok, homeLat: 91 }).success).toBe(false);
    expect(onboardingSchema.safeParse({ ...ok, homeLng: -181 }).success).toBe(false);
    expect(onboardingSchema.safeParse({ ...ok, radiusKm: 4 }).success).toBe(false);
    expect(onboardingSchema.safeParse({ ...ok, radiusKm: 12.5 }).success).toBe(false);
    expect(onboardingSchema.safeParse({ ...ok, homeLabel: "x".repeat(81) }).success).toBe(false);
    expect(onboardingSchema.safeParse({ ...ok, displayName: "x".repeat(61) }).success).toBe(false);
  });
});
