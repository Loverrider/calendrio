import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { beforeEach, describe, expect, it } from "vitest";
import type { OnboardingPayload } from "@/lib/contracts";
import { createMemoryRepo, resetMemoryRepo } from "./memory-repo";

const BLANK = { imageUrl: null, subtitle: null, kind: "other" } as const;

const payload: OnboardingPayload = {
  firstName: "Chiara",
  lastName: "Rossi",
  birthDate: "1995-04-03",
  interests: ["music", "music.rock", "sport"],
  homeLat: 45.46,
  homeLng: 9.19,
  homeLabel: "Milano",
  radiusKm: 60,
  follows: [
    { category: "music", name: "Marta Venti", externalId: "x1", imageUrl: null, subtitle: null, kind: "artist" },
    { category: "sport", name: "AC Navigli", externalId: null, ...BLANK },
  ],
};

describe("memory repo: onboarding e segui", () => {
  beforeEach(() => {
    process.env.ORBIT_MOCK_DATA_DIR = fs.mkdtempSync(path.join(os.tmpdir(), "orbit-"));
    resetMemoryRepo();
  });

  it("completeOnboarding salva profilo, interessi e segui", async () => {
    const r = createMemoryRepo();
    await r.completeOnboarding(payload);
    const p = await r.getProfile();
    expect(p).toMatchObject({ firstName: "Chiara", lastName: "Rossi", displayName: "Chiara", birthDate: "1995-04-03", homeLabel: "Milano", radiusKm: 60 });
    expect(p?.onboardedAt).not.toBeNull();
    expect(p?.interests).toEqual(["music", "music.rock", "sport"]);
    expect((await r.listFollows()).map((f) => f.name)).toEqual(["Marta Venti", "AC Navigli"]);
  });

  it("ripetere l'onboarding sostituisce i segui e mantiene onboardedAt", async () => {
    const r = createMemoryRepo();
    await r.completeOnboarding(payload);
    const first = await r.getProfile();
    await r.completeOnboarding({ ...payload, interests: ["arts"], follows: [{ category: "arts", name: "Compagnia del Molo", externalId: null, ...BLANK }] });
    const second = await r.getProfile();
    expect(second?.interests).toEqual(["arts"]);
    expect(second?.onboardedAt).toBe(first?.onboardedAt);
    expect((await r.listFollows()).map((f) => f.name)).toEqual(["Compagnia del Molo"]);
  });

  it("saveIdentity cambia nome, cognome e data di nascita senza toccare il resto", async () => {
    const r = createMemoryRepo();
    await r.completeOnboarding(payload);
    await r.saveIdentity({ firstName: "Marta", lastName: "Bianchi", birthDate: "1990-01-15" });
    const p = await r.getProfile();
    expect(p).toMatchObject({ firstName: "Marta", lastName: "Bianchi", displayName: "Marta", birthDate: "1990-01-15", homeLabel: "Milano", radiusKm: 60 });
    expect(p?.interests).toEqual(["music", "music.rock", "sport"]);
    expect(await r.listFollows()).toHaveLength(2);
  });

  it("saveOnboarding (impostazioni) non tocca segui e dati personali", async () => {
    const r = createMemoryRepo();
    await r.completeOnboarding(payload);
    await r.saveOnboarding({ homeLat: 41.9, homeLng: 12.5, homeLabel: "Roma", radiusKm: 30, interests: ["film"] });
    const p = await r.getProfile();
    expect(p).toMatchObject({ homeLabel: "Roma", firstName: "Chiara", birthDate: "1995-04-03" });
    expect(await r.listFollows()).toHaveLength(2);
  });

  it("addFollow ignora i duplicati nella stessa categoria", async () => {
    const r = createMemoryRepo();
    const a = await r.addFollow({ category: "music", name: "Nebbia Rossa", externalId: null, ...BLANK });
    const b = await r.addFollow({ category: "music", name: "  nebbia rossa ", externalId: null, ...BLANK });
    const c = await r.addFollow({ category: "arts", name: "Nebbia Rossa", externalId: null, ...BLANK });
    expect(b.id).toBe(a.id);
    expect(c.id).not.toBe(a.id);
    expect(await r.listFollows()).toHaveLength(2);
    await r.removeFollow(a.id);
    expect((await r.listFollows()).map((f) => f.id)).toEqual([c.id]);
  });

  it("salva e rilegge immagine, sottotitolo e tipo", async () => {
    const r = createMemoryRepo();
    const img = "https://cdn-images.dzcdn.net/images/artist/abc/250x250.jpg";
    await r.completeOnboarding({ ...payload, follows: [{ category: "music", name: "Radiohead", externalId: null, imageUrl: img, subtitle: "Artista · 4,1 Mln fan", kind: "artist" }] });
    expect(await r.listFollows()).toMatchObject([{ name: "Radiohead", imageUrl: img, subtitle: "Artista · 4,1 Mln fan", kind: "artist" }]);
    const added = await r.addFollow({ category: "sport", name: "Inter", externalId: null, imageUrl: null, subtitle: "Calcio · Serie A", kind: "team" });
    expect(added).toMatchObject({ subtitle: "Calcio · Serie A", kind: "team", imageUrl: null });
  });

  it("segui salvati senza i nuovi campi ricevono i valori predefiniti", async () => {
    const dir = process.env.ORBIT_MOCK_DATA_DIR!;
    const old = { id: "f1", category: "music", name: "Vecchio", externalId: null, createdAt: "2026-01-01T00:00:00Z" };
    fs.writeFileSync(path.join(dir, "db.json"), JSON.stringify({ profile: { id: "x" }, events: [], feedback: [], follows: [old] }));
    (globalThis as unknown as { __orbitMemState?: unknown }).__orbitMemState = undefined;
    expect(await createMemoryRepo().listFollows()).toEqual([{ ...old, imageUrl: null, subtitle: null, kind: "other" }]);
  });

  it("stati degli avvisi: upsert e reset", async () => {
    const r = createMemoryRepo();
    await r.setAlertState("fixture:a", "dismissed");
    await r.setAlertState("fixture:b", "added");
    await r.setAlertState("fixture:a", "added");
    expect(await r.listAlertStates()).toEqual([
      { alertId: "fixture:a", action: "added" },
      { alertId: "fixture:b", action: "added" },
    ]);
    await r.addFollow({ category: "music", name: "X", externalId: null, ...BLANK });
    resetMemoryRepo();
    expect(await r.listAlertStates()).toEqual([]);
    expect(await r.listFollows()).toEqual([]);
  });

  it("legge un db.json vecchio senza i nuovi campi", async () => {
    const dir = process.env.ORBIT_MOCK_DATA_DIR!;
    fs.writeFileSync(path.join(dir, "db.json"), JSON.stringify({ profile: { id: "x", displayName: "Old", homeLat: null, homeLng: null, homeLabel: null, radiusKm: 50, onboardedAt: null, interests: [] }, events: [], feedback: [] }));
    (globalThis as unknown as { __orbitMemState?: unknown }).__orbitMemState = undefined;
    const r = createMemoryRepo();
    expect(await r.listFollows()).toEqual([]);
    expect((await r.getProfile())?.firstName).toBeNull();
  });
});
