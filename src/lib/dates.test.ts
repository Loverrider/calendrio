import { describe, expect, it } from "vitest";
import { addDaysKey, eachDayKey, localDateKey, weekdayIt } from "./dates";

describe("dates", () => {
  it("localDateKey uses Europe/Rome", () => {
    expect(localDateKey(new Date("2026-06-15T22:30:00Z"))).toBe("2026-06-16");
    expect(localDateKey("2026-01-15T22:30:00Z")).toBe("2026-01-15");
    expect(localDateKey("2026-01-15T23:30:00Z")).toBe("2026-01-16");
  });
  it("addDaysKey crosses month/year/leap", () => {
    expect(addDaysKey("2026-12-31", 1)).toBe("2027-01-01");
    expect(addDaysKey("2028-02-28", 1)).toBe("2028-02-29");
    expect(addDaysKey("2026-03-01", -1)).toBe("2026-02-28");
  });
  it("weekdayIt", () => {
    expect(weekdayIt("2026-12-16")).toBe("mercoledì");
    expect(weekdayIt("2026-12-19")).toBe("sabato");
    expect(weekdayIt("2026-12-20")).toBe("domenica");
    expect(weekdayIt("2026-12-21")).toBe("lunedì");
  });
  it("eachDayKey inclusive", () => {
    expect(eachDayKey("2026-12-30", "2027-01-02")).toEqual(["2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02"]);
    expect(eachDayKey("2026-12-30", "2026-12-30")).toHaveLength(1);
  });
});

import { romeMidnightIso } from "./dates";
describe("romeMidnightIso", () => {
  it("handles winter and summer offsets", () => {
    expect(romeMidnightIso("2026-01-10")).toBe("2026-01-10T00:00:00+01:00");
    expect(romeMidnightIso("2026-07-10")).toBe("2026-07-10T00:00:00+02:00");
  });
});
