import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { chapterChanges } from "@/lib/chapterEdits";
import { cn } from "@/lib/cn";
import { changes, closeGaps, lensOf, shortName, type TrackClip } from "@/lib/hookTrack";
import type { ChaptersView, HookPickView, HookView, Storyboard, Take } from "@/types/narration";

interface HookChangesBadgeProps {
  hook: HookView;
  clips: TrackClip[];
  /** Picks seen rendered (so a deleted one is listed). */
  rendered: HookPickView[];
  storyboard: Storyboard | undefined;
  /** The body chapters with their edits (undefined = none loaded). */
  chapters?: ChaptersView;
  /** The joined video's stem (the route key): what the commands name. */
  stem: string;
  takes: Take[];
  onChange: (clips: TrackClip[]) => void;
  /** Discard all: the hook and the chapter edits. */
  onDiscard: () => void;
}

/** What the PC runs to apply the edits (after `story-pull <stem>` when the edits came from elsewhere). */
export function applyCommands(stem: string): string[] {
  return [`uv run story-join --apply-edits ${stem}`, `uv run story-push ${stem}`];
}

/** "3 hook changes, 2 chapter changes · apply on this PC ▾", or "no changes". */
export function badgeText(hookN: number, chapterN: number): string {
  if (!hookN && !chapterN) return "no changes";
  const plural = (n: number, what: string) => `${n} ${what} change${n === 1 ? "" : "s"}`;
  return `${plural(hookN, "hook")}, ${plural(chapterN, "chapter")} · apply on this PC ▾`;
}

/**
 * The changes badge: the hook and chapter change counts, and a popover with
 * one line per change (hook lines with their own undo), close the empty
 * spaces, discard all (hook and chapters), and the commands that apply them
 * on this PC (copyable).
 */
export function HookChangesBadge({
  hook,
  clips,
  rendered,
  storyboard,
  chapters,
  stem,
  takes,
  onChange,
  onDiscard,
}: HookChangesBadgeProps) {
  const [copied, setCopied] = useState(false);
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [open]);

  const list = changes(hook, rendered, (p) => shortName(p, storyboard));
  // Saved before this page opened and not visible as a line (e.g. a deletion).
  const lines = hook.dirty && !list.length ? [{ text: "changed earlier", undo: null }] : list;
  const n = lines.length;
  const chapterLines = chapters ? chapterChanges(chapters) : [];
  const m = chapters?.change_count ?? 0;
  const chaptersDirty = !!chapters?.dirty;
  const dirty = hook.dirty || n > 0 || chaptersDirty;
  const takesOverHook = takes.some((t) => t.start_s < hook.rendered_intro_s);
  const commands = applyCommands(stem);
  const gameOf = (round: string) =>
    storyboard?.games.find((g) => g.round === round)?.label.split(" ")[0] ?? round;
  async function copy() {
    try {
      await navigator.clipboard.writeText(commands.join("\n"));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // no clipboard (insecure context): the text is selectable
    }
  }

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className={cn(
          "inline-flex items-center rounded border px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider",
          dirty
            ? "border-warn bg-warn-glow text-warn"
            : "border-border bg-transparent text-text-muted",
        )}
      >
        {dirty ? badgeText(n, m) : "no changes"}
      </button>
      {open && (
        <div className="surface-elevated absolute right-0 top-full z-40 mt-1 w-96 max-w-[90vw] space-y-2 rounded-lg border border-border p-3 text-left">
          <h3 className="font-mono text-[10px] uppercase tracking-wider text-text-muted">
            hook changes
          </h3>
          {n === 0 ? (
            <p className="font-mono text-xs text-text-dim">Nothing changed in the hook.</p>
          ) : (
            <ul className="space-y-1">
              {lines.map((c, i) => (
                <li key={i} className="flex items-center gap-2 font-mono text-xs text-text-primary">
                  <span className="min-w-0 flex-1">{c.text}</span>
                  {c.undo && (
                    <Button size="sm" onClick={() => onChange(c.undo(clips))}>
                      undo
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
          {chapters && (
            <>
              <h3 className="pt-1 font-mono text-[10px] uppercase tracking-wider text-text-muted">
                chapter changes
              </h3>
              {chapters.note ? (
                <p className="font-mono text-xs text-text-dim">{chapters.note}</p>
              ) : chapterLines.length === 0 ? (
                <p className="font-mono text-xs text-text-dim">
                  {chaptersDirty ? "changed earlier" : "Nothing changed in the chapters."}
                </p>
              ) : (
                <ul className="space-y-1">
                  {chapterLines.map((c) => (
                    <li key={`${c.round}:${c.id}`} className="font-mono text-xs text-text-primary">
                      {gameOf(c.round)} · {c.title}: {c.text}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
          {hook.dirty && takesOverHook && (
            <p className="font-mono text-xs text-warn">
              takes over the hook will not line up after the re-join
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              disabled={hook.empty_space_s < 0.05}
              onClick={() => onChange(closeGaps(clips, lensOf(hook)))}
            >
              close the empty spaces
            </Button>
            <Button
              size="sm"
              variant="danger"
              disabled={!hook.dirty && !chaptersDirty}
              onClick={onDiscard}
            >
              discard all changes
            </Button>
          </div>
          <h3 className="flex items-center pt-1 font-mono text-[10px] uppercase tracking-wider text-text-muted">
            apply on this PC
            <Button size="sm" className="ml-auto" onClick={() => void copy()}>
              {copied ? "copied" : "copy"}
            </Button>
          </h3>
          <pre className="select-all whitespace-pre-wrap break-all rounded bg-bg-base px-2 py-1 font-mono text-xs text-text-primary">
            {commands.join("\n")}
          </pre>
          <p className="select-all break-all rounded bg-bg-base px-2 py-1 font-mono text-[10px] text-text-muted">
            {hook.edits_file}
          </p>
        </div>
      )}
    </div>
  );
}
