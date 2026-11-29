import { describe, expect, it } from "vitest";
// The golden table shared with api/tests/test_story_chapter_edits.py (its case
// format is documented at the top of that file). Imported as JSON: the web
// has no node types, and vitest reads files outside `web/` directly.
import goldenJson from "../../../../api/tests/fixtures/chapter_edits_golden.json";
import type { ChaptersView, EditChapter, HookView } from "@/types/narration";
import {
  bodyLayout,
  chapterChanges,
  chaptersView,
  clampChapter,
  dropChapter,
  editsOfView,
  limits,
  mapFromViews,
  pieces,
  restoreChapter,
  seekBody,
  splitChapter,
  validateChapters,
  type ChapterEditsFile,
  type ChapterMap,
} from "../chapterEdits";

type Json = Record<string, unknown>;

interface GoldenCase {
  name: string;
  edge: number | null;
  op: "clamp" | "split" | "drop" | "restore" | "view";
  args: Json;
  map_overrides?: Json;
  given?: Record<string, Partial<EditChapter>[]>;
  edits?: Json;
  expect: Json;
}

interface Golden {
  video: string;
  map: ChapterMap;
  edits: ChapterEditsFile;
  cases: GoldenCase[];
}

const GOLDEN = goldenJson as unknown as Golden;
const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x)) as T;

const mapOf = (overrides?: Json): ChapterMap => clone({ ...GOLDEN.map, ...(overrides ?? {}) });
const editsOf = (chapters?: Record<string, Partial<EditChapter>[]>): ChapterEditsFile =>
  clone({ ...GOLDEN.edits, chapters: (chapters ?? {}) as Record<string, EditChapter[]> });

function inputs(c: GoldenCase): [ChapterMap, ChapterEditsFile] {
  const jm = mapOf(c.map_overrides);
  const edits = c.edits ? (clone(c.edits) as unknown as ChapterEditsFile) : editsOf(c.given);
  return [jm, edits];
}

function checkView(view: ChaptersView, expected: Json) {
  const got = JSON.parse(JSON.stringify(view)) as Json & {
    games: (Json & { round: string; pieces: Json[] })[];
  };
  for (const [key, want] of Object.entries(expected)) {
    if (key === "pieces") {
      const byRound = new Map(got.games.map((g) => [g.round, g.pieces]));
      for (const [rnd, wantPieces] of Object.entries(want as Record<string, Json[]>)) {
        const have = byRound.get(rnd)!;
        expect(
          have.map((p) => p.id),
          rnd,
        ).toEqual(wantPieces.map((p) => p.id));
        have.forEach((h, i) => {
          const w = wantPieces[i]!;
          expect(Object.fromEntries(Object.keys(w).map((k) => [k, h[k]])), String(h.id)).toEqual(w);
        });
      }
    } else if (key === "games") {
      const wantGames = want as Json[];
      expect(got.games.length).toBe(wantGames.length);
      got.games.forEach((h, i) => {
        const w = wantGames[i]!;
        expect(Object.fromEntries(Object.keys(w).map((k) => [k, h[k]]))).toEqual(w);
      });
    } else {
      expect(got[key], key).toEqual(want);
    }
  }
}

function run(c: GoldenCase, jm: ChapterMap, edits: ChapterEditsFile) {
  const a = c.args as {
    round: string;
    piece_id: string;
    start_s: number;
    end_s: number;
    keep: "start" | "end";
    rec_t: number;
    new_id?: string;
  };
  switch (c.op) {
    case "clamp":
      return clampChapter(jm, edits, a.round, a.piece_id, a.start_s, a.end_s, a.keep);
    case "split":
      return splitChapter(jm, edits, a.round, a.piece_id, a.rec_t, a.new_id);
    case "drop":
      return dropChapter(jm, edits, a.round, a.piece_id);
    case "restore":
      return restoreChapter(jm, edits, a.round, a.piece_id);
    case "view":
      return chaptersView(jm, edits);
  }
}

describe("golden table (same cases as the Python test)", () => {
  it("covers the spec edges", () => {
    const edges = new Set(GOLDEN.cases.map((c) => c.edge));
    for (const e of [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 13, 14, 16, 17])
      expect(edges.has(e)).toBe(true);
  });

  for (const c of GOLDEN.cases) {
    it(c.name, () => {
      const [jm, edits] = inputs(c);
      const want = c.expect;
      if ("error" in want) {
        expect(() => run(c, jm, edits)).toThrowError(
          new RegExp(`^${String(want.error).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`),
        );
        return;
      }
      const out = run(c, jm, edits);
      if (c.op === "clamp") {
        const [s, e, notes] = out as [number, number, string[]];
        expect({ start_s: s, end_s: e, notes }).toEqual(want);
      } else if (c.op === "view") {
        checkView(out as ChaptersView, want);
      } else {
        const file = out as ChapterEditsFile;
        expect(file.chapters).toEqual(want.chapters);
        expect(file.schema_version).toBe(2);
        if (want.view) checkView(chaptersView(jm, file), want.view as Json);
      }
    });
  }
});

describe("the rest of the pure API (as the Python unit tests)", () => {
  it("without a recording length only stops at neighbours", () => {
    const jm = mapOf();
    jm.games[0]!.rec_duration_s = null;
    const e = editsOf();
    expect(limits(jm, e, "r1", "r1:close@400.0")).toEqual([330.5, Infinity]);
    expect(clampChapter(jm, e, "r1", "r1:close@400.0", 0, 500, "start")).toEqual([0, 500, []]);
    expect(chaptersView(jm, e).games[0]!.pieces.at(-1)!.limit_hi_rec_s).toBeNull();
  });

  it("names unknown rounds and pieces", () => {
    const jm = mapOf();
    const e = editsOf();
    expect(() => clampChapter(jm, e, "r9", "x", 0, 0, "start")).toThrow("unknown round: r9");
    expect(() => dropChapter(jm, e, "r1", "r1:nope")).toThrow("unknown chapter id: r1:nope");
    expect(() => restoreChapter(jm, e, "r1", "r1:p01")).toThrow("not dropped");
  });

  it("splits with a fresh 8-hex id and nests", () => {
    const jm = mapOf();
    const out = splitChapter(jm, editsOf(), "r1", "r1:early@50.0", 100);
    const right = out.chapters!.r1![1]!;
    expect(right.id).toMatch(/^[0-9a-f]{8}$/);
    expect(right.split_from).toBe("r1:early@50.0");
    const out2 = splitChapter(jm, out, "r1", right.id, 150, "n0000002");
    const ps = pieces(jm, out2).r1!;
    expect(
      ps.slice(0, 3).map((p) => [p.id, p.parent_id, p.rec_start_s, p.rec_end_s, p.protect_start]),
    ).toEqual([
      ["r1:early@50.0", "r1:early@50.0", 50, 100, true],
      [right.id, "r1:early@50.0", 100, 150, false],
      ["n0000002", "r1:early@50.0", 150, 200, false],
    ]);
    expect(ps.slice(0, 3).map((p) => p.title)).toEqual([
      "Early game",
      "Early game · 2",
      "Early game · 3",
    ]);
    const dropped = dropChapter(jm, out2, "r1", right.id);
    expect(dropped.chapters!.r1!.map((c) => c.dropped)).toEqual([false, true, false]);
  });

  it("snaps the split point to 0.1 half up", () => {
    const out = splitChapter(mapOf(), editsOf(), "r1", "r1:p01", 250.05, "b0000001");
    expect(out.chapters!.r1![1]!.rec_split_s).toBe(250.1);
    expect(out.chapters!.r1![0]!.end_s).toBe(-9.9);
  });

  it("refuses to split a dropped piece or reuse an id", () => {
    const jm = mapOf();
    const e = editsOf({ r1: [{ id: "r1:p01", dropped: true }] });
    expect(() => splitChapter(jm, e, "r1", "r1:p01", 250, "a0000001")).toThrow("dropped");
    expect(() => splitChapter(jm, editsOf(), "r1", "r1:p01", 250, "r1:p02")).toThrow(
      "already used",
    );
  });

  it("refuses a restore without room", () => {
    const e = editsOf({
      r1: [
        { id: "r1:p01", dropped: true },
        { id: "r1:early@50.0", end_s: 99.5 },
      ],
    });
    expect(() => restoreChapter(mapOf(), e, "r1", "r1:p01")).toThrow("no room");
  });

  it("validates whole chapter parts", () => {
    const jm = mapOf();
    const v = (chapters: Record<string, Partial<EditChapter>[]>) =>
      validateChapters(jm, chapters as Record<string, EditChapter[]>);
    expect(() => v({ r9: [] })).toThrow("unknown round: r9");
    expect(() => v({ r1: [{ id: "zz" }] })).toThrow("unknown chapter id: zz");
    expect(() => v({ r1: [{ id: "r1:p01" }, { id: "r1:p01", start_s: 1 }] })).toThrow(
      "duplicate chapter id: r1:p01",
    );
    expect(() => v({ r1: [{ id: "a1", split_from: "r1:nope", rec_split_s: 250 }] })).toThrow(
      "unknown split_from: r1:nope",
    );
    expect(() => v({ r1: [{ id: "a1", split_from: "r1:p01" }] })).toThrow("rec_split_s");
    expect(() => v({ r1: [{ id: "a1", split_from: "r1:p01", rec_split_s: 280 }] })).toThrow(
      "outside",
    );
    expect(() => v({ r1: [{ id: "r1:early@50.0", dropped: true }] })).toThrow(
      "the opening keeps its start",
    );
    expect(() => v({ r1: [{ id: "r1:p02", dropped: true }] })).toThrow(
      "remove it from the hook first",
    );
    expect(() =>
      v({
        r1: [
          { id: "r1:p02", end_s: -15 },
          { id: "a1", split_from: "r1:p02", rec_split_s: 315 },
        ],
      }),
    ).toThrow("a hook clip spans this point");
    expect(() =>
      v({
        r1: [
          { id: "r1:p01", end_s: -19 },
          { id: "a1", split_from: "r1:p01", rec_split_s: 241 },
        ],
      }),
    ).toThrow("too close to the edge to split");
    expect(() => validateChapters(mapOf({ schema_version: 2 }), {})).toThrow("re-join on master");
  });

  it("validate clamps and normalises", () => {
    const out = validateChapters(mapOf(), {
      r1: [
        { id: "r1:close@400.0", start_s: 0, end_s: -5 },
        { id: "r1:p01", start_s: 0, end_s: 100 },
        { id: "r1:early@50.0" },
      ] as EditChapter[],
      r2: [],
    });
    expect(out).toEqual({
      r1: [
        {
          id: "r1:p01",
          start_s: 0,
          end_s: 39.5,
          dropped: false,
          split_from: null,
          rec_split_s: null,
        },
      ],
    });
  });

  it("validate: an extend earlier never trims the untouched neighbour", () => {
    expect(
      validateChapters(mapOf(), { r1: [{ id: "r1:p01", start_s: 100 }] as EditChapter[] }),
    ).toEqual({
      r1: [
        {
          id: "r1:p01",
          start_s: 39.5,
          end_s: 0,
          dropped: false,
          split_from: null,
          rec_split_s: null,
        },
      ],
    });
  });

  it("the view skips pieces a stale file names", () => {
    const e = editsOf({
      r1: [
        { id: "r1:gone", start_s: 3 },
        { id: "a1", split_from: "r1:gone", rec_split_s: 250 },
      ],
    });
    const v = chaptersView(mapOf(), e);
    expect(v.games[0]!.pieces.map((p) => p.id)).toEqual([
      "r1:early@50.0",
      "r1:p01",
      "r1:p02",
      "r1:close@400.0",
    ]);
    expect(v.change_count).toBe(0);
  });

  it("stale_edits compares with the digest given", () => {
    const e = editsOf();
    expect(chaptersView(mapOf(), e, "sha256:golden").stale_edits).toBe(false);
    expect(chaptersView(mapOf(), e, "sha256:other").stale_edits).toBe(true);
    expect(chaptersView(mapOf(), null, "sha256:other").edits_digest).toBeNull();
  });
});

/** The hook view the page has: the map's pick with its base window. */
const hookView = (): HookView =>
  ({
    picks: [
      {
        id: "hk000001",
        chapter_id: "r1:p02",
        at_s: 0,
        start_s: 0,
        end_s: 0,
        base_rec_start_s: 305,
        base_rec_end_s: 325,
      },
    ],
  }) as unknown as HookView;

describe("rebuilding the rules from the views (what the page has)", () => {
  it("the same view comes back from mapFromViews + editsOfView", () => {
    for (const given of [
      {},
      { r1: [{ id: "r1:p01", start_s: 5 }] },
      {
        r1: [
          { id: "r1:close@400.0", end_s: -10 },
          { id: "e0000001", split_from: "r1:close@400.0", rec_split_s: 410 },
        ],
      },
      { r1: [{ id: "r1:p01", dropped: true }], r2: [{ id: "r2:early@20.0", end_s: -30 }] },
    ] as Record<string, Partial<EditChapter>[]>[]) {
      const jm = mapOf();
      const e = editsOf(given);
      const view = chaptersView(jm, e, "d");
      const jm2 = mapFromViews(view, hookView());
      const e2 = { ...e, chapters: editsOfView(view) };
      expect(chaptersView(jm2, e2, "d")).toEqual(view);
      expect(editsOfView(view)).toEqual(validateChapters(jm, e.chapters!));
    }
  });

  it("the rebuilt map keeps the hook rules", () => {
    const view = chaptersView(mapOf(), editsOf(), "d");
    const jm2 = mapFromViews(view, hookView());
    const e = { ...editsOf(), chapters: {} };
    expect(() => dropChapter(jm2, e, "r1", "r1:p02")).toThrow("remove it from the hook first");
    expect(clampChapter(jm2, e, "r1", "r1:p02", -10, 0, "end")).toEqual([
      -5,
      0,
      ["a hook clip uses this part"],
    ]);
  });
});

// --- the lane ---------------------------------------------------------------

const viewWith = (given: Record<string, Partial<EditChapter>[]> = {}) =>
  chaptersView(mapOf(), editsOf(given), "d");

describe("bodyLayout", () => {
  it("unchanged: every piece sits where it is rendered", () => {
    const lay = bodyLayout(viewWith(), 420);
    expect(lay.games.map((g) => [g.round, g.vs, g.ve, g.shift])).toEqual([
      ["r1", 20, 240, 0],
      ["r2", 240, 420, 0],
    ]);
    expect(lay.games[0]!.pieces.map((p) => [p.piece.id, p.vs, p.ve])).toEqual([
      ["r1:early@50.0", 20, 170],
      ["r1:p01", 170, 190],
      ["r1:p02", 190, 220],
      ["r1:close@400.0", 220, 240],
    ]);
    expect(lay.totalS).toBe(420);
  });

  it("ripples: a longer chapter pushes the rest, a dropped one pulls it in", () => {
    // p01 starts 5 s earlier (+5), p02... unchanged; r2's early ends 30 s sooner (−30)
    const lay = bodyLayout(
      viewWith({
        r1: [{ id: "r1:p01", start_s: 5 }],
        r2: [{ id: "r2:early@20.0", end_s: -30 }],
      }),
      420,
    );
    const g1 = lay.games[0]!;
    expect(g1.pieces.map((p) => [p.piece.id, p.vs, p.ve])).toEqual([
      ["r1:early@50.0", 20, 170],
      ["r1:p01", 170, 195],
      ["r1:p02", 195, 225],
      ["r1:close@400.0", 225, 245],
    ]);
    expect(g1.pieces[1]!.hatched).toEqual([{ vs: 170, ve: 175 }]);
    expect([g1.ve, g1.shift]).toEqual([245, 5]);
    const g2 = lay.games[1]!;
    expect([g2.vs, g2.ve, g2.shift]).toEqual([245, 395, -25]);
    expect(g2.pieces.map((p) => [p.vs, p.ve])).toEqual([
      [245, 345],
      [345, 365],
      [365, 395],
    ]);
    expect(lay.totalS).toBe(395);

    const dropped = bodyLayout(viewWith({ r1: [{ id: "r1:p01", dropped: true }] }), 420);
    expect(dropped.games[0]!.pieces.map((p) => p.piece.id)).not.toContain("r1:p01");
    expect(dropped.games[0]!.ve).toBe(220);
    expect(dropped.games[1]!.vs).toBe(220);
    expect(dropped.totalS).toBe(400);
  });

  it("keeps the cards between chapters as rendered", () => {
    const jm = mapOf();
    // a 2 s card before p01: the chapters after it sit 2 s later in the mp4
    const ch = jm.games[0]!.chapters;
    [ch[1]!, ch[2]!, ch[3]!].forEach((c) => {
      c.video_start_s += 2;
      c.video_end_s = (c.video_end_s ?? 0) + 2;
    });
    const view = chaptersView(jm, editsOf({ r1: [{ id: "r1:early@50.0", end_s: -10 }] }), "d");
    const lay = bodyLayout(view, 420);
    expect(lay.games[0]!.pieces.map((p) => [p.vs, p.ve])).toEqual([
      [20, 160],
      [162, 182],
      [182, 212],
      [212, 232],
    ]);
  });
});

describe("seekBody", () => {
  const extended = viewWith({
    r1: [
      { id: "r1:early@50.0", start_s: 5 },
      { id: "r1:p01", start_s: -4, end_s: 3 },
    ],
  });
  const lay = bodyLayout(extended, 420);

  it("plays rendered footage where it is in the mp4", () => {
    const plain = bodyLayout(viewWith(), 420);
    expect(seekBody(10, plain)).toEqual({ videoS: 10, hold: false });
    expect(seekBody(180, plain)).toEqual({ videoS: 180, hold: false });
    expect(seekBody(300, plain)).toEqual({ videoS: 300, hold: false });
    expect(seekBody(420, plain)).toEqual({ videoS: 420, hold: false });
  });

  it("skips a trimmed-away start", () => {
    // early grew 5 s at the start (hatched 20..25), p01 lost 4 s at its start
    const p01 = lay.games[0]!.pieces[1]!;
    expect([p01.vs, p01.ve]).toEqual([175, 194]);
    // first second of p01 on the lane = recording 244 = mp4 170 + 4
    expect(seekBody(175, lay)).toEqual({ videoS: 174, hold: false });
  });

  it("holds a frame of the piece inside a hatched range", () => {
    // gained before the early game: hold its first rendered frame
    expect(seekBody(22, lay)).toEqual({ videoS: 20, hold: true });
    expect(seekBody(25, lay)).toEqual({ videoS: 20, hold: false });
    // p01 ends 3 s later (hatched 191..194): hold its last rendered frame
    const s = seekBody(192, lay);
    expect(s.hold).toBe(true);
    expect(s.videoS).toBeCloseTo(190 - 1 / 30, 6);
  });

  it("after the edited game the mp4 slides by the net change", () => {
    // r1 net: +5 −4 +3 = +4
    expect(lay.games[0]!.shift).toBe(4);
    expect(seekBody(300, lay)).toEqual({ videoS: 296, hold: false });
    expect(seekBody(-1, lay)).toEqual({ videoS: null, hold: false });
  });
});

describe("chapterChanges", () => {
  const text = (given: Record<string, Partial<EditChapter>[]>) =>
    chapterChanges(viewWith(given)).map((c) => c.text);

  it("says what changed in the owner's words", () => {
    expect(text({ r1: [{ id: "r1:p01", start_s: 2, end_s: -3.5 }] })).toEqual([
      "starts 2 s earlier · ends 3.5 s sooner",
    ]);
    expect(text({ r1: [{ id: "r1:p01", start_s: -1.25, end_s: 4 }] })).toEqual([
      "starts 1.25 s later · ends 4 s later",
    ]);
    expect(text({ r1: [{ id: "r1:p01", dropped: true }] })).toEqual(["dropped"]);
  });

  it("a split reads once, at the game clock", () => {
    // r2 offset 5: recording 190 = game 3:05
    const changes = chapterChanges(
      viewWith({
        r2: [
          { id: "r2:p01", end_s: -10 },
          { id: "s0000001", split_from: "r2:p01", rec_split_s: 190 },
        ],
      }),
    );
    expect(changes.map((c) => [c.id, c.text])).toEqual([["s0000001", "split at 3:05"]]);
    const later = chapterChanges(
      viewWith({
        r1: [
          { id: "r1:close@400.0", end_s: -8 },
          { id: "e0000001", split_from: "r1:close@400.0", rec_split_s: 412, end_s: 2 },
        ],
      }),
    );
    expect(later.map((c) => c.text)).toEqual(["split at 6:52 · ends 2 s later"]);
  });

  it("an unchanged view has no changes", () => {
    expect(chapterChanges(viewWith())).toEqual([]);
  });
});
