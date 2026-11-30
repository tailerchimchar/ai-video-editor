import { describe, expect, it } from "vitest";
import type { GameAudioRegion } from "@/types/narration";
import { clampRegions, MIN_REGION_S, splitRegion } from "../regions";

const r = (id: string, start_s: number, end_s: number): GameAudioRegion => ({
  id,
  start_s,
  end_s,
  level: 0.5,
});

describe("clampRegions", () => {
  it("cuts regions at the video's end and drops what is left too short", () => {
    const out = clampRegions(
      [r("a", 10, 20), r("b", 95, 110), r("c", 99.9, 104), r("d", 120, 130)],
      100,
    );
    expect(out).toEqual([r("a", 10, 20), r("b", 95, 100)]);
  });
  it("leaves regions alone while the duration is unknown", () => {
    const regions = [r("a", 10, 200)];
    expect(clampRegions(regions, 0)).toBe(regions);
  });
  it("returns the same list when nothing changes", () => {
    const regions = [r("a", 10, 20)];
    expect(clampRegions(regions, 100)).toBe(regions);
  });
});

describe("splitRegion", () => {
  const regions = [r("a", 10, 20), r("b", 30, 40)];
  it("splits one region into two halves of the same level, in place", () => {
    const out = splitRegion(regions, "b", 34, () => "n1");
    expect(out).toEqual([r("a", 10, 20), r("b", 30, 34), r("n1", 34, 40)]);
    expect(regions).toEqual([r("a", 10, 20), r("b", 30, 40)]); // untouched
  });
  it("refuses a split too close to an edge or outside the region", () => {
    expect(splitRegion(regions, "a", 10.1)).toBeNull();
    expect(splitRegion(regions, "a", 19.9)).toBeNull();
    expect(splitRegion(regions, "a", 25)).toBeNull();
    expect(splitRegion(regions, "zzz", 15)).toBeNull();
  });
  it("accepts a split exactly MIN_REGION_S inside the edge", () => {
    expect(splitRegion(regions, "a", 10 + MIN_REGION_S, () => "n")).toHaveLength(3);
  });
});
