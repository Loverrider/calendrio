import { describe, expect, it } from "vitest";
import { addDaysKey, addMonthsKey, eachDayKey, localDateKey, monthGridRange, romeDateTimeToIso, weekdayIt, weekStartKey } from "./dates";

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

describe("romeDateTimeToIso", () => {
  it("inverno e estate", () => {
    expect(romeDateTimeToIso("2026-12-16", "20:00")).toBe("2026-12-16T20:00:00+01:00");
    expect(romeDateTimeToIso("2026-07-01", "20:00")).toBe("2026-07-01T20:00:00+02:00");
  });
  it("passaggio all'ora legale 2026-03-29", () => {
    expect(romeDateTimeToIso("2026-03-29", "01:30")).toBe("2026-03-29T01:30:00+01:00");
    expect(romeDateTimeToIso("2026-03-29", "03:30")).toBe("2026-03-29T03:30:00+02:00");
    expect(romeDateTimeToIso("2026-03-29", "12:00")).toBe("2026-03-29T12:00:00+02:00");
  });
  it("passaggio all'ora solare 2026-10-25", () => {
    expect(romeDateTimeToIso("2026-10-25", "01:30")).toBe("2026-10-25T01:30:00+02:00");
    expect(romeDateTimeToIso("2026-10-25", "03:30")).toBe("2026-10-25T03:30:00+01:00");
    expect(romeDateTimeToIso("2026-10-25", "20:00")).toBe("2026-10-25T20:00:00+01:00");
  });
});

describe("griglie calendario", () => {
  it("weekStartKey e mesi", () => {
    expect(weekStartKey("2026-12-16")).toBe("2026-12-14");
    expect(weekStartKey("2026-12-20")).toBe("2026-12-14");
    expect(addMonthsKey("2026-12-16", 1)).toBe("2027-01-01");
    expect(monthGridRange("2026-12-16")).toEqual({ from: "2026-11-30", to: "2027-01-03" });
  });
});
