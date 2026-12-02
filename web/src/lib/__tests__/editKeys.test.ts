import { describe, expect, it } from "vitest";
import { blocksBrowser, editKeyOf, isTyping, type KeyLike } from "../editKeys";

const k = (key: string, mods: Partial<KeyLike> = {}): KeyLike => ({
  key,
  ctrlKey: false,
  metaKey: false,
  shiftKey: false,
  target: null,
  ...mods,
});

describe("editKeyOf", () => {
  it("reads the editing keys", () => {
    expect(editKeyOf(k("z", { ctrlKey: true }), false)).toBe("undo");
    expect(editKeyOf(k("Z", { ctrlKey: true, shiftKey: true }), false)).toBe("redo");
    expect(editKeyOf(k("y", { metaKey: true }), false)).toBe("redo");
    expect(editKeyOf(k("s", { ctrlKey: true }), false)).toBe("split");
    expect(editKeyOf(k("Delete"), false)).toBe("delete");
    expect(editKeyOf(k("Backspace"), false)).toBe("delete");
    expect(editKeyOf(k("Escape"), false)).toBe("escape");
    expect(editKeyOf(k("s"), false)).toBe("split");
    expect(editKeyOf(k("S", { shiftKey: true }), false)).toBeNull();
    expect(editKeyOf(k("a"), false)).toBeNull();
    expect(editKeyOf(k("Delete", { ctrlKey: true }), false)).toBeNull();
  });

  it("copy and paste", () => {
    expect(editKeyOf(k("c", { ctrlKey: true }), false)).toBe("copy");
    expect(editKeyOf(k("v", { metaKey: true }), false)).toBe("paste");
    expect(editKeyOf(k("c"), false)).toBeNull();
    const input = { tagName: "INPUT" } as unknown as EventTarget;
    expect(editKeyOf(k("c", { ctrlKey: true, target: input }), false)).toBeNull();
  });

  it("never fires while typing or recording", () => {
    const input = { tagName: "INPUT" } as unknown as EventTarget;
    const area = { tagName: "TEXTAREA" } as unknown as EventTarget;
    const editable = { tagName: "DIV", isContentEditable: true } as unknown as EventTarget;
    expect(isTyping(input) && isTyping(area) && isTyping(editable)).toBe(true);
    expect(isTyping({ tagName: "DIV" } as unknown as EventTarget)).toBe(false);
    expect(editKeyOf(k("Delete", { target: input }), false)).toBeNull();
    expect(editKeyOf(k("z", { ctrlKey: true, target: area }), false)).toBeNull();
    expect(editKeyOf(k("s", { ctrlKey: true }), true)).toBeNull();
    expect(editKeyOf(k("s", { target: input }), false)).toBeNull();
  });

  it("Ctrl+S always blocks the browser's save dialog", () => {
    expect(blocksBrowser(k("s", { ctrlKey: true }))).toBe(true);
    expect(
      blocksBrowser(
        k("S", { metaKey: true, target: { tagName: "INPUT" } as unknown as EventTarget }),
      ),
    ).toBe(true);
    expect(blocksBrowser(k("s"))).toBe(false);
  });
});
