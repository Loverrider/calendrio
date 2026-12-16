import { describe, expect, it } from "vitest";
import { CITIES } from "./cities";

describe("CITIES", () => {
  it("nomi unici e coordinate valide", () => {
    const names = CITIES.map((c) => c.name);
    expect(new Set(names).size).toBe(names.length);
    expect(CITIES.length).toBeGreaterThanOrEqual(30);
    for (const c of CITIES) {
      expect(c.lat).toBeGreaterThan(35);
      expect(c.lat).toBeLessThan(48);
      expect(c.lng).toBeGreaterThan(6);
      expect(c.lng).toBeLessThan(19);
    }
  });
});
