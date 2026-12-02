import { describe, expect, it } from "vitest";
import goldenJson from "../../../../api/tests/fixtures/chapter_edits_golden.json";
import type { EditChapter } from "@/types/narration";
import {
  clampChapter,
  splitChapter,
  type ChapterEditsFile,
  type ChapterMap,
} from "../chapterEdits";
import { withOffsets } from "../bodyPreview";
import { changedParts, createEditHistory, sameData, travel } from "../editHistory";
import type { TrackClip } from "../hookTrack";

type Chapters = Record<string, EditChapter[]>;
const GOLDEN = goldenJson as unknown as { map: ChapterMap; edits: ChapterEditsFile };
const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x)) as T;

const clip = (id: string, at_s: number): TrackClip => ({
  id,
  chapter_id: "r1:p02",
  at_s,
  start_s: 0,
  end_s: 0,
});

describe("sameData / changedParts", () => {
  it("compares plain data, key order and undefined keys ignored", () => {
    expect(sameData({ a: 1, b: [1, { c: 2 }] }, { b: [1, { c: 2 }], a: 1 })).toBe(true);
    expect(sameData({ a: 1, x: undefined }, { a: 1 })).toBe(true);
    expect(sameData([1, 2], [2, 1])).toBe(false);
    expect(sameData({}, [])).toBe(false);
  });

  it("names only the parts that differ and are known on both sides", () => {
    const a = { picks: [clip("a", 0)], chapters: {} as Chapters };
    expect(changedParts(a, clone(a))).toEqual({});
    expect(changedParts(a, { ...a, picks: [clip("a", 1)] })).toEqual({ picks: [clip("a", 1)] });
    expect(changedParts({ picks: a.picks }, { picks: a.picks, chapters: { r1: [] } })).toEqual({});
  });
});

describe("one history for the hook and the chapters (D32, spec edge 11)", () => {
  it("undoes a mixed history (hook move, chapter trim, split) exactly and redoes it", () => {
    const jm = clone(GOLDEN.map);
    const file = (chapters: Chapters): ChapterEditsFile => ({ ...clone(GOLDEN.edits), chapters });
    const h = createEditHistory<TrackClip[], Chapters>();

    const picks0 = [clip("hk000001", 0)];
    const ch0: Chapters = {};
    h.seed("picks", picks0);
    h.seed("chapters", ch0);
    expect(h.canUndo).toBe(false);

    // 1. hook move
    const picks1 = [clip("hk000001", 3)];
    h.record("picks", picks1);
    // 2. chapter trim (through the rules, as the lane does)
    const [s, e] = clampChapter(jm, file(ch0), "r1", "r1:p01", 0, -4, "start");
    const ch1 = withOffsets(ch0, "r1", "r1:p01", s, e);
    h.record("chapters", ch1);
    // 3. split the opening
    const ch2 = splitChapter(jm, file(ch1), "r1", "r1:early@50.0", 120, "e0000001").chapters;
    h.record("chapters", ch2);
    expect(h.current).toEqual({ picks: picks1, chapters: ch2 });

    const u1 = h.undo()!;
    expect(u1.state).toEqual({ picks: picks1, chapters: ch1 });
    expect(u1.changed).toEqual({ chapters: ch1 });
    const u2 = h.undo()!;
    expect(u2.state).toEqual({ picks: picks1, chapters: ch0 });
    expect(u2.changed).toEqual({ chapters: ch0 });
    const u3 = h.undo()!;
    expect(u3.state).toEqual({ picks: picks0, chapters: ch0 });
    expect(u3.changed).toEqual({ picks: picks0 });
    expect(h.undo()).toBeNull();

    expect(h.redo()!.changed).toEqual({ picks: picks1 });
    expect(h.redo()!.changed).toEqual({ chapters: ch1 });
    const r3 = h.redo()!;
    expect(r3.changed).toEqual({ chapters: ch2 });
    expect(r3.state).toEqual({ picks: picks1, chapters: ch2 });
    expect(h.redo()).toBeNull();
  });

  it("a part that loads late is filled into the earlier states", () => {
    const h = createEditHistory<TrackClip[], Chapters>();
    h.seed("picks", [clip("a", 0)]);
    h.record("picks", [clip("a", 2)]);
    h.seed("chapters", {}); // the chapters query answered after the move
    h.record("chapters", { r1: [] });
    expect(h.undo()!.changed).toEqual({ chapters: {} });
    expect(h.undo()!).toEqual({
      state: { picks: [clip("a", 0)], chapters: {} },
      changed: { picks: [clip("a", 0)] },
    });
  });

  it("a new step clears the redo; a no-op save is no step", () => {
    const h = createEditHistory<TrackClip[], Chapters>();
    h.seed("picks", [clip("a", 0)]);
    h.seed("chapters", {});
    h.record("picks", [clip("a", 1)]);
    h.record("picks", [clip("a", 1)]);
    h.undo();
    h.record("chapters", { r1: [] });
    expect(h.canRedo).toBe(false);
    expect(h.undo()!.changed).toEqual({ chapters: {} });
    expect(h.undo()).toBeNull();
  });

  it("discard all is one step over both parts", () => {
    const h = createEditHistory<TrackClip[], Chapters>();
    h.seed("picks", [clip("a", 0)]);
    h.seed("chapters", {});
    h.record("picks", [clip("a", 4)]);
    const dropped: Chapters = {
      r1: [
        { id: "r1:p01", start_s: 0, end_s: 0, dropped: true, split_from: null, rec_split_s: null },
      ],
    };
    h.record("chapters", dropped);
    h.recordBoth({ picks: [clip("a", 0)], chapters: {} });
    expect(h.undo()!.changed).toEqual({ picks: [clip("a", 4)], chapters: dropped });
  });
});

describe("travel", () => {
  it("saves only the changed part and moves back once on a refusal", () => {
    const h = createEditHistory<TrackClip[], Chapters>();
    h.seed("picks", [clip("a", 0)]);
    h.seed("chapters", {});
    h.record("chapters", { r1: [] });
    const saved: string[] = [];
    expect(
      travel(h, "undo", {
        picks: () => saved.push("picks"),
        chapters: (_v, onError) => {
          saved.push("chapters");
          onError();
          onError();
        },
      }),
    ).toBe(true);
    expect(saved).toEqual(["chapters"]);
    expect(h.current).toEqual({ picks: [clip("a", 0)], chapters: { r1: [] } });
    expect(travel(h, "redo", {})).toBe(false);
  });
});

describe("game-audio regions are a part of the one history", () => {
  type Region = { id: string; start_s: number; end_s: number; level: number };
  const reg = (id: string, start_s: number, level = 0.5): Region => ({
    id,
    start_s,
    end_s: start_s + 5,
    level,
  });
  it("records region steps beside the hook and chapters and saves only regions on undo", () => {
    const h = createEditHistory<TrackClip[], Chapters, Region[]>();
    h.seed("picks", [clip("a", 0)]);
    h.seed("regions", []);
    h.record("regions", [reg("r1", 10)]);
    h.record("regions", [reg("r1", 10, 0.25)]); // re-levelled
    h.seed("chapters", {}); // loads late: filled into every earlier state
    expect(h.current).toEqual({ picks: [clip("a", 0)], chapters: {}, regions: [reg("r1", 10, 0.25)] });
    const saved: string[] = [];
    travel(h, "undo", {
      picks: () => saved.push("picks"),
      chapters: () => saved.push("chapters"),
      regions: (v) => saved.push(`regions:${v[0]?.level}`),
    });
    expect(saved).toEqual(["regions:0.5"]);
    travel(h, "undo", { regions: (v) => saved.push(`regions:${v.length}`) });
    expect(saved).toEqual(["regions:0.5", "regions:0"]);
    expect(h.canUndo).toBe(false);
  });
  it("a discard of the hook and chapters keeps the regions in that step", () => {
    const h = createEditHistory<TrackClip[], Chapters, Region[]>();
    h.seed("picks", [clip("a", 0)]);
    h.seed("chapters", {});
    h.seed("regions", [reg("r1", 10)]);
    h.record("picks", [clip("a", 3)]);
    h.recordBoth({ picks: [clip("a", 0)], chapters: {} });
    expect(h.current.regions).toEqual([reg("r1", 10)]);
    const step = h.undo();
    expect(step?.changed).toEqual({ picks: [clip("a", 3)] });
  });
});

describe("sfx part", () => {
  it("records its own step and names only sfx as changed", () => {
    const h = createEditHistory<TrackClip[], Chapters, unknown[], { id: string }[]>();
    h.seed("picks", []);
    h.seed("sfx", [{ id: "a" }]);
    h.record("sfx", [{ id: "a" }, { id: "b" }]);
    const step = h.undo();
    expect(step?.changed).toEqual({ sfx: [{ id: "a" }] });
    expect(h.redo()?.changed).toEqual({ sfx: [{ id: "a" }, { id: "b" }] });
  });
});
