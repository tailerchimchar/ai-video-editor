import { describe, expect, it } from "vitest";
import type { SfxCue } from "@/types/narration";
import { addCue, clipOf, moveCue, pasteCue, patchCue, removeCue } from "../sfxEdits";

const cue = (id: string, at_s: number, extra: Partial<SfxCue> = {}): SfxCue => ({
  id,
  kind: "kill",
  at_s,
  volume: 0.8,
  muted: false,
  anchor: null,
  at_game: null,
  ...extra,
});

const ids = (cues: SfxCue[]) => cues.map((c) => c.id);
let n = 0;
const newId = () => `n${++n}`;

describe("sfxEdits", () => {
  it("addCue inserts sorted with the volume and no pin", () => {
    const out = addCue([cue("a", 1), cue("c", 9)], "death", 5, 0.9, 100, newId);
    expect(ids(out)).toEqual(["a", "n1", "c"]);
    expect(out[1]).toEqual({ id: "n1", kind: "death", at_s: 5, volume: 0.9, muted: false, anchor: null, at_game: null });
  });
  it("moveCue clamps to the video and clears the pins", () => {
    const anchor = { chapter_id: "r1:p02", offset_s: 1, hook: false, round: "r1", rec_s: 301 };
    const pinned = cue("a", 50, { anchor, at_game: "r1" });
    expect(moveCue([pinned], "a", -1, 100)[0]).toMatchObject({ at_s: 0, anchor: null, at_game: null });
    expect(moveCue([pinned], "a", 999, 100)[0]?.at_s).toBe(100);
    expect(ids(moveCue([cue("a", 1), cue("b", 5)], "a", 8, 100))).toEqual(["b", "a"]);
  });
  it("pasteCue copies kind and volume under a new id at the playhead", () => {
    const out = pasteCue([cue("a", 1)], { kind: "whoosh", volume: 0.5 }, 3, 100, newId);
    expect(out[1]).toMatchObject({ id: "n2", kind: "whoosh", volume: 0.5, at_s: 3, muted: false });
    expect(pasteCue([], { kind: "kill", volume: 1 }, 500, 100, newId)[0]?.at_s).toBe(100);
  });
  it("patchCue changes one cue only", () => {
    const out = patchCue([cue("a", 1), cue("b", 2)], "b", { muted: true, volume: 0.3 });
    expect(out[0]).toEqual(cue("a", 1));
    expect(out[1]).toMatchObject({ muted: true, volume: 0.3, at_s: 2 });
  });
  it("removeCue and clipOf", () => {
    expect(ids(removeCue([cue("a", 1), cue("b", 2)], "a"))).toEqual(["b"]);
    expect(clipOf(cue("a", 1, { volume: 0.25 }))).toEqual({ kind: "kill", volume: 0.25 });
  });
});
