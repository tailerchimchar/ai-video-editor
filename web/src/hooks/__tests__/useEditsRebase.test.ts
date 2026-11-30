import { describe, expect, it } from "vitest";
import { droppedLabel, rebaseSummary } from "../useEditsRebase";

describe("rebaseSummary", () => {
  it("says how many edits were kept and left out", () => {
    const s = rebaseSummary({
      kept: 3,
      dropped: [
        {
          kind: "hook",
          id: "hk000002",
          round: null,
          reason: "its chapter is not in the video any more",
        },
        { kind: "chapter", id: "r2:p01", round: "r2", reason: "remove it from the hook first" },
      ],
    });
    expect(s.text).toBe("rebased: 3 kept, 2 left out");
    expect(s.dropped).toHaveLength(2);
  });

  it("nothing left out", () => {
    expect(rebaseSummary({ kept: 1, dropped: [] }).text).toBe("rebased: 1 kept, 0 left out");
  });
});

describe("droppedLabel", () => {
  it("names the hook clip or the chapter with its round, then why", () => {
    expect(droppedLabel({ kind: "hook", id: "hk000002", round: null, reason: "gone" })).toBe(
      "hook clip hk000002: gone",
    );
    expect(droppedLabel({ kind: "chapter", id: "r2:p01", round: "r2", reason: "gone" })).toBe(
      "chapter r2:p01 (r2): gone",
    );
  });
});
