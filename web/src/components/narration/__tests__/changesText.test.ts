import { describe, expect, it } from "vitest";
import { applyCommands, badgeText } from "../HookChangesBadge";
import { parseWrittenChapters } from "../StoryboardPanel";

describe("changes badge", () => {
  it("counts both kinds of changes", () => {
    expect(badgeText(3, 2)).toBe("3 hook changes, 2 chapter changes · apply on this PC ▾");
    expect(badgeText(1, 0)).toBe("1 hook change, 0 chapter changes · apply on this PC ▾");
    expect(badgeText(0, 0)).toBe("no changes");
  });

  it("gives the apply commands for the stem", () => {
    expect(applyCommands("joined_x")).toEqual([
      "uv run story-join --apply-edits joined_x",
      "uv run story-push joined_x",
    ]);
  });
});

describe("parseWrittenChapters", () => {
  it("reads round → edits with defaults; absent = null", () => {
    expect(parseWrittenChapters('{"hook": {}}')).toBeNull();
    expect(parseWrittenChapters('{"chapters": {"r1": [{"id": "r1:p01", "end_s": -2}]}}')).toEqual({
      r1: [
        {
          id: "r1:p01",
          start_s: 0,
          end_s: -2,
          dropped: false,
          split_from: null,
          rec_split_s: null,
        },
      ],
    });
  });

  it("names what is wrong", () => {
    expect(parseWrittenChapters("{")).toContain("not valid JSON");
    expect(parseWrittenChapters('{"chapters": []}')).toBe(
      "expected chapters to be {round: [edits]}",
    );
    expect(parseWrittenChapters('{"chapters": {"r1": [{}]}}')).toBe(
      "every chapter edit in r1 needs an id",
    );
  });
});
