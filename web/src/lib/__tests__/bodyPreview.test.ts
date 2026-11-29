import { describe, expect, it } from "vitest";
import goldenJson from "../../../../api/tests/fixtures/chapter_edits_golden.json";
import type { EditChapter } from "@/types/narration";
import {
  bodyLayout,
  chaptersView,
  seekBody,
  type ChapterEditsFile,
  type ChapterMap,
} from "../chapterEdits";
import {
  bodySegments,
  bodyTimeOf,
  enterSegment,
  holdRanges,
  indexAtLane,
  locate,
  markerLaneS,
  seekSegments,
  stepAt,
  withOffsets,
} from "../bodyPreview";

type Given = Record<string, Partial<EditChapter>[]>;
const GOLDEN = goldenJson as unknown as { map: ChapterMap; edits: ChapterEditsFile };
const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x)) as T;
const layOf = (given: Given = {}) =>
  bodyLayout(
    chaptersView(
      clone(GOLDEN.map),
      { ...clone(GOLDEN.edits), chapters: given as Record<string, EditChapter[]> },
      "d",
    ),
    420,
  );

const EXTENDED: Given = {
  r1: [
    { id: "r1:early@50.0", start_s: 5 },
    { id: "r1:p01", start_s: -4, end_s: 3 },
  ],
};

const CASES: Given[] = [
  {},
  EXTENDED,
  { r1: [{ id: "r1:p01", dropped: true }], r2: [{ id: "r2:early@20.0", end_s: -30 }] },
  {
    r1: [
      { id: "r1:close@400.0", end_s: -8 },
      { id: "e0000001", split_from: "r1:close@400.0", rec_split_s: 412, end_s: 2 },
    ],
  },
];

describe("bodySegments", () => {
  it("covers the lane without gaps and agrees with seekBody everywhere", () => {
    for (const given of CASES) {
      const lay = layOf(given);
      const segs = bodySegments(lay);
      expect(segs[0]!.ls).toBe(0);
      expect(segs[segs.length - 1]!.le).toBeCloseTo(lay.totalS, 6);
      segs.slice(1).forEach((s, i) => expect(s.ls).toBeCloseTo(segs[i]!.le, 6));
      for (let t = 0; t <= lay.totalS; t += 0.25) {
        const a = seekSegments(t, segs);
        const b = seekBody(t, lay);
        expect(a.hold, `t=${t}`).toBe(b.hold);
        expect(a.videoS!, `t=${t}`).toBeCloseTo(b.videoS!, 6);
      }
    }
  });

  it("plays footage back to the lane second it came from", () => {
    for (const given of CASES) {
      const segs = bodySegments(layOf(given));
      for (const s of segs) {
        if (s.kind !== "play") continue;
        const mid = (s.ls + s.le) / 2;
        expect(bodyTimeOf(seekSegments(mid, segs).videoS!, segs)).toBeCloseTo(mid, 6);
      }
    }
  });

  it("an unchanged body is one straight play", () => {
    const segs = bodySegments(layOf());
    for (const s of segs) expect(s.kind === "play" && s.vs === s.ls).toBe(true);
    expect(holdRanges(segs)).toEqual([]);
  });
});

describe("playing with the edits (D20, D23, D39)", () => {
  const segs = bodySegments(layOf(EXTENDED));

  it("lists the footage that renders on apply", () => {
    expect(holdRanges(segs)).toEqual([
      { ls: 20, le: 25 },
      { ls: 191, le: 194 },
    ]);
  });

  it("skips footage trimmed away: no lane second shows it", () => {
    // p01 lost 4 s at its start: mp4 170..174
    expect(bodyTimeOf(172, segs)).toBeNull();
    expect(locate(172, segs)).toMatchObject({ kind: "seek", videoS: 174 });
  });

  it("at the end of a piece the player seeks over the trimmed start of the next", () => {
    const i = indexAtLane(100, segs); // inside the early game
    expect(stepAt(segs, i, 120)).toEqual({ kind: "none" });
    const next = stepAt(segs, i, 170.02);
    expect(next).toMatchObject({ kind: "seek", index: i + 1 });
    expect(next.kind === "seek" && next.videoS).toBeCloseTo(174.02, 6);
  });

  it("holds the last rendered frame for footage an extend adds, then plays on", () => {
    const p01 = indexAtLane(180, segs);
    const hold = stepAt(segs, p01, 190.01);
    expect(hold).toMatchObject({ kind: "hold", index: p01 + 1, holdS: 3 });
    expect(hold.kind === "hold" && hold.videoS).toBeCloseTo(190 - 1 / 30, 6);
    // after the hold: p02 starts where the mp4 has it
    expect(enterSegment(segs, p01 + 2)).toEqual({ kind: "seek", index: p01 + 2, videoS: 190 });
  });

  it("footage that runs on needs no seek; a click in a hold holds", () => {
    const plain = bodySegments(layOf({ r2: [{ id: "r2:early@20.0", end_s: -30 }] }));
    const i = indexAtLane(100, plain);
    expect(stepAt(plain, i, plain[i]!.le + 0.01)).toMatchObject({ kind: "enter", index: i + 1 });
    expect(seekSegments(22, segs)).toMatchObject({ hold: true, videoS: 20 });
  });

  it("a far jump of the video is located again", () => {
    const i = indexAtLane(100, segs);
    expect(stepAt(segs, i, 300)).toMatchObject({ kind: "enter" });
    expect(stepAt(segs, segs.length - 1, 1000)).toEqual({ kind: "end" });
  });
});

describe("withOffsets", () => {
  it("sets an existing entry or adds one", () => {
    const base = {
      r1: [{ id: "a", start_s: 1, end_s: 0, dropped: false, split_from: null, rec_split_s: null }],
    };
    expect(withOffsets(base, "r1", "a", 2, -1).r1).toEqual([
      { id: "a", start_s: 2, end_s: -1, dropped: false, split_from: null, rec_split_s: null },
    ]);
    expect(withOffsets(base, "r2", "b", 0, 3).r2![0]).toMatchObject({ id: "b", end_s: 3 });
    expect(base.r1[0]!.start_s).toBe(1);
  });
});

describe("markerLaneS", () => {
  it("a game start follows its game; other markers follow their footage", () => {
    const lay = layOf(EXTENDED);
    const segs = bodySegments(lay);
    expect(markerLaneS(20, "game", lay, segs)).toBe(20); // the opening grew 5 s earlier: still the game's start
    expect(markerLaneS(240, "game", lay, segs)).toBe(244); // game 2 slid by r1's net +4
    expect(markerLaneS(250, "cue", lay, segs)).toBe(254);
    expect(markerLaneS(172, "cue", lay, segs)).toBeNull(); // trimmed away
    const plain = layOf();
    expect(markerLaneS(240, "game", plain, bodySegments(plain))).toBe(240);
  });
});
