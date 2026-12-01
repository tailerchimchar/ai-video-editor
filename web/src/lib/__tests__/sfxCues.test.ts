import { describe, expect, it } from "vitest";
import type { BodyLayout, BodySpan } from "../chapterEdits";
import { sfxCues } from "../sfxCues";

const span = (vs: number, ve: number, recStart: number, events: [number, string][]): BodySpan =>
  ({
    vs,
    ve,
    hatched: [],
    piece: { rec_start_s: recStart, events: events.map(([rec_s, kind]) => ({ rec_s, kind })) },
  }) as unknown as BodySpan;

const lay: BodyLayout = {
  totalS: 100,
  games: [
    {
      round: "r1",
      vs: 18,
      ve: 60,
      shift: 0,
      pieces: [
        span(18, 40, 100, [
          [105, "kill"],
          [110, "death"],
          [130, "kill"], // trimmed off the end of this piece
        ]),
        span(40, 60, 200, [
          [195, "kill"], // trimmed off the start
          [210, "kill"],
          [212, "ward"], // no sound for it
        ]),
      ],
    },
  ],
};

describe("sfxCues", () => {
  it("puts kills and deaths where each piece renders, whooshes at the swipes", () => {
    expect(sfxCues(lay, 0, [18])).toEqual([
      { at_s: 18, kind: "whoosh" },
      { at_s: 23, kind: "kill" },
      { at_s: 28, kind: "death" },
      { at_s: 50, kind: "kill" },
    ]);
  });

  it("moves the events by the lane offset, not the swipes", () => {
    expect(sfxCues(lay, 2, [5]).map((c) => c.at_s)).toEqual([5, 25, 30, 52]);
  });
});
