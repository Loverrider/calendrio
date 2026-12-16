import { describe, expect, it } from "vitest";
import { TM_SEGMENTS, allTopicKeys, getTopic, parentKey, segmentIdsFor, topicKeysFromClassification, topicLabel } from "./topics";

describe("topics", () => {
  it("chiavi uniche", () => {
    const k = allTopicKeys();
    expect(new Set(k).size).toBe(k.length);
  });
  it("parentKey", () => {
    expect(parentKey("music.techno")).toBe("music");
    expect(parentKey("music")).toBeNull();
  });
  it("segmentIdsFor deduplica e mappa i figli alla radice", () => {
    expect(segmentIdsFor(["music.rock", "music.jazz", "music"])).toEqual([TM_SEGMENTS.music]);
    expect(segmentIdsFor(["music.rock", "sport.calcio"]).sort()).toEqual([TM_SEGMENTS.music, TM_SEGMENTS.sport].sort());
  });
  it("classificazione Ticketmaster", () => {
    const k = topicKeysFromClassification("Music", "Dance/Electronic");
    expect(k).toContain("music");
    expect(k).toContain("music.techno");
    expect(topicKeysFromClassification("MUSIC", "rock")).toContain("music.rock");
    expect(topicKeysFromClassification("Unknown", "Nope")).toEqual([]);
  });
  it("label e getTopic", () => {
    expect(topicLabel("music.techno")).toBe("Techno / Elettronica");
    expect(getTopic("nope")).toBeUndefined();
  });
});
