import { describe, expect, it } from "vitest";
import { addDaysKey, localDateKey } from "./dates";
import { ageOn, identitySchema, onboardingPayloadSchema } from "./schemas";

const today = localDateKey(new Date());
const yearsAgo = (n: number, extraDays = 0) => {
  const [y, m, d] = today.split("-").map(Number);
  return addDaysKey(new Date(Date.UTC(y - n, m - 1, d)).toISOString().slice(0, 10), extraDays);
};

const valid = {
  firstName: "  Chiara ",
  lastName: "D'Angelo-Rossi",
  birthDate: yearsAgo(30),
  interests: ["music", "music.techno"],
  homeLat: 45.46,
  homeLng: 9.19,
  homeLabel: "Milano",
  radiusKm: 50,
  follows: [{ category: "music", name: " Marta Venti ", externalId: null }],
};
const error = (v: unknown) => {
  const r = onboardingPayloadSchema.safeParse(v);
  return r.success ? null : r.error.issues[0].message;
};

describe("onboardingPayloadSchema", () => {
  it("accetta un payload valido e normalizza i nomi", () => {
    const r = onboardingPayloadSchema.safeParse(valid);
    expect(r.success).toBe(true);
    if (r.success) {
      expect(r.data.firstName).toBe("Chiara");
      expect(r.data.follows[0].name).toBe("Marta Venti");
    }
  });
  it("accetta nomi con accenti", () => {
    expect(onboardingPayloadSchema.safeParse({ ...valid, firstName: "Zoë", lastName: "Müller Già" }).success).toBe(true);
  });
  it("rifiuta nomi con cifre o vuoti", () => {
    expect(error({ ...valid, firstName: "R2D2" })).toMatch(/Nome/);
    expect(error({ ...valid, lastName: "   " })).toMatch(/Cognome/);
  });
  it("rifiuta chi ha 13 anni, accetta chi ne ha 14 oggi", () => {
    expect(error({ ...valid, birthDate: yearsAgo(14, 1) })).toMatch(/14 anni/);
    expect(onboardingPayloadSchema.safeParse({ ...valid, birthDate: yearsAgo(14) }).success).toBe(true);
  });
  it("rifiuta date future, inesistenti e troppo vecchie", () => {
    expect(error({ ...valid, birthDate: addDaysKey(today, 1) })).toMatch(/futuro/);
    expect(error({ ...valid, birthDate: "2001-02-30" })).toMatch(/non valida/);
    expect(error({ ...valid, birthDate: "boh" })).toMatch(/non valida/);
    expect(error({ ...valid, birthDate: yearsAgo(111) })).toMatch(/non valida/);
  });
  it("aggiunge la radice mancante dei sottogeneri", () => {
    const r = onboardingPayloadSchema.parse({ ...valid, interests: ["sport.calcio", "sport.calcio", "arts"] });
    expect(r.interests).toEqual(["sport", "sport.calcio", "arts"]);
  });
  it("rifiuta interessi vuoti o sconosciuti", () => {
    expect(error({ ...valid, interests: [] })).toMatch(/interesse/);
    expect(error({ ...valid, interests: ["boh"] })).toMatch(/non valido/);
  });
  it("deduplica i segui senza distinguere maiuscole, per categoria", () => {
    const r = onboardingPayloadSchema.parse({
      ...valid,
      follows: [
        { category: "music", name: "Marta Venti", externalId: "a" },
        { category: "music", name: "marta venti", externalId: null },
        { category: "sport", name: "Marta Venti", externalId: null },
      ],
    });
    expect(r.follows.map((f) => `${f.category}:${f.name}`)).toEqual(["music:Marta Venti", "sport:Marta Venti"]);
    expect(r.follows[0].externalId).toBe("a");
  });
  it("limiti sui segui", () => {
    const many = Array.from({ length: 31 }, (_, i) => ({ category: "music", name: `Band ${i}`, externalId: null }));
    expect(error({ ...valid, follows: many })).toMatch(/30/);
    expect(error({ ...valid, follows: [{ category: "family", name: "x", externalId: null }] })).toMatch(/Categoria/);
    expect(error({ ...valid, follows: [{ category: "music", name: "x".repeat(81), externalId: null }] })).toMatch(/lungo/);
    expect(error({ ...valid, follows: [{ category: "music", name: "x", externalId: "y".repeat(65) }] })).toMatch(/Identificativo/);
  });
  it("segui: immagine non valida -> null, sottotitolo e tipo con valori predefiniti", () => {
    const parse = (f: object) => onboardingPayloadSchema.parse({ ...valid, follows: [{ category: "music", name: "X", externalId: null, ...f }] }).follows[0];
    expect(parse({})).toMatchObject({ imageUrl: null, subtitle: null, kind: "other" });
    expect(parse({ imageUrl: "https://evil.example/a.png" }).imageUrl).toBeNull();
    expect(parse({ imageUrl: "http://cdn-images.dzcdn.net/a.png" }).imageUrl).toBeNull();
    expect(parse({ imageUrl: "https://cdn-images.dzcdn.net/a.png" }).imageUrl).toBe("https://cdn-images.dzcdn.net/a.png");
    expect(parse({ kind: "team", subtitle: "  Calcio · Serie A " })).toMatchObject({ kind: "team", subtitle: "Calcio · Serie A" });
    expect(parse({ kind: "boh" }).kind).toBe("other");
    expect(parse({ subtitle: "   " }).subtitle).toBeNull();
    expect(error({ ...valid, follows: [{ category: "music", name: "x", externalId: null, subtitle: "s".repeat(81) }] })).toMatch(/sottotitolo/);
  });
  it("stessi limiti di zona e raggio del vecchio schema", () => {
    expect(error({ ...valid, radiusKm: 4 })).not.toBeNull();
    expect(error({ ...valid, homeLat: 91 })).not.toBeNull();
    expect(error({ ...valid, homeLabel: " " })).toMatch(/posizione/);
  });
});

describe("ageOn", () => {
  it("conta gli anni compiuti", () => {
    expect(ageOn("2000-06-15", "2026-06-14")).toBe(25);
    expect(ageOn("2000-06-15", "2026-06-15")).toBe(26);
  });
});

describe("identitySchema", () => {
  const ok = { firstName: " Chiara ", lastName: "Rossi", birthDate: yearsAgo(30) };
  it("accetta nome, cognome e data valida e ripulisce gli spazi", () => {
    const r = identitySchema.safeParse(ok);
    expect(r.success).toBe(true);
    if (r.success) expect(r.data.firstName).toBe("Chiara");
  });
  it("rifiuta un nome vuoto", () => {
    const r = identitySchema.safeParse({ ...ok, firstName: "   " });
    expect(r.success).toBe(false);
    if (!r.success) expect(r.error.issues[0].message).toMatch(/Nome/);
  });
  it("rifiuta chi ha meno di 14 anni", () => {
    const r = identitySchema.safeParse({ ...ok, birthDate: yearsAgo(14, 1) });
    expect(r.success).toBe(false);
    if (!r.success) expect(r.error.issues[0].message).toMatch(/14 anni/);
  });
});
