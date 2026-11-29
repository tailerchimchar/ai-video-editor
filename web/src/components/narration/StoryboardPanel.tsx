import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { chapterChanges, editsOfView } from "@/lib/chapterEdits";
import { cn } from "@/lib/cn";
import { sameData } from "@/lib/editHistory";
import { addChapter, newPickId, type TrackClip } from "@/lib/hookTrack";
import { clock } from "@/lib/time";
import type {
  ChaptersView,
  EditChapter,
  HookPickView,
  HookView,
  Storyboard,
} from "@/types/narration";

type ChapterEdits = Record<string, EditChapter[]>;

interface StoryboardPanelProps {
  storyboard: Storyboard | undefined;
  hook: HookView;
  clips: TrackClip[];
  /** Picks the view no longer has (deleted), for base windows. */
  extra: HookPickView[];
  /** Save a pick list; resolves to the error message, or null. */
  onApply: (clips: TrackClip[]) => Promise<string | null>;
  /** The body chapters with their edits (undefined until loaded / without a hook). */
  chapters?: ChaptersView;
  /** Save a whole `chapters` part (undefined = read only); resolves to the error, or null. */
  onApplyChapters?: (chapters: ChapterEdits) => Promise<string | null>;
  /** Bring a dropped chapter back. */
  onRestore?: (round: string, pieceId: string) => Promise<string | null>;
}

/** The storyboard with the hook as the editable pick list and the chapter edits (round → edits). */
function shownJson(
  storyboard: Storyboard,
  hook: HookView,
  clips: TrackClip[],
  chapters?: ChaptersView,
): string {
  const picks = [...clips].sort((a, b) => a.at_s - b.at_s);
  return JSON.stringify(
    {
      ...storyboard,
      hook: { mode: hook.mode, title: hook.title, picks },
      chapters: chapters ? editsOfView(chapters) : undefined,
    },
    null,
    1,
  );
}

/**
 * The `chapters` part of what was written: null when absent, else round →
 * edits (each needs an `id`; the server checks the rest and its message
 * shows).
 */
export function parseWrittenChapters(text: string): ChapterEdits | null | string {
  let obj: unknown;
  try {
    obj = JSON.parse(text);
  } catch (e) {
    return `not valid JSON: ${(e as Error).message}`;
  }
  const raw = (obj as { chapters?: unknown } | null)?.chapters;
  if (raw === undefined || raw === null) return null;
  if (typeof raw !== "object" || Array.isArray(raw)) {
    return "expected chapters to be {round: [edits]}";
  }
  const out: ChapterEdits = {};
  for (const [round, list] of Object.entries(raw as Record<string, unknown>)) {
    if (!Array.isArray(list)) return `chapters.${round} must be a list`;
    const entries: EditChapter[] = [];
    for (const e of list as Record<string, unknown>[]) {
      if (!e || typeof e.id !== "string") return `every chapter edit in ${round} needs an id`;
      const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : 0);
      entries.push({
        id: e.id,
        start_s: num(e.start_s),
        end_s: num(e.end_s),
        dropped: e.dropped === true,
        split_from: typeof e.split_from === "string" ? e.split_from : null,
        rec_split_s: typeof e.rec_split_s === "number" ? e.rec_split_s : null,
      });
    }
    out[round] = entries;
  }
  return out;
}

/**
 * Read what was written: only `hook.picks` is taken. A pick needs a
 * `chapter_id`; a missing `id` gets a new one, a missing `at_s` goes after
 * the previous pick. The server checks the chapters (its message shows).
 */
export function parseWritten(text: string): TrackClip[] | string {
  let obj: unknown;
  try {
    obj = JSON.parse(text);
  } catch (e) {
    return `not valid JSON: ${(e as Error).message}`;
  }
  const list = (obj as { hook?: { picks?: unknown } } | null)?.hook?.picks;
  if (!Array.isArray(list)) return "expected hook.picks to be a list";
  const out: TrackClip[] = [];
  let at = 0;
  for (const raw of list as Record<string, unknown>[]) {
    if (!raw || typeof raw.chapter_id !== "string") return "every pick needs a chapter_id";
    const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : 0);
    at = typeof raw.at_s === "number" ? Math.max(0, raw.at_s) : at;
    out.push({
      id: typeof raw.id === "string" && raw.id ? raw.id : newPickId(),
      chapter_id: raw.chapter_id,
      at_s: at,
      start_s: num(raw.start_s),
      end_s: num(raw.end_s),
    });
  }
  return out;
}

/**
 * The whole joined video as data (read-only), collapsed to its header by
 * default. "write" turns it into a text box; "apply" saves its
 * `hook.picks`.
 */
export function StoryboardPanel({
  storyboard,
  hook,
  clips,
  extra,
  onApply,
  chapters,
  onApplyChapters,
  onRestore,
}: StoryboardPanelProps) {
  const [open, setOpen] = useState(false);
  const [writing, setWriting] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);

  /** "add to the hook": first empty space that fits, else the end of the track. */
  async function add(chapterId: string, len: number) {
    setApplying(true);
    const err = await onApply(addChapter(clips, chapterId, len, hook, extra));
    setApplying(false);
    setError(err);
  }

  async function restore(round: string, pieceId: string) {
    if (!onRestore) return;
    setApplying(true);
    const err = await onRestore(round, pieceId);
    setApplying(false);
    setError(err);
  }

  async function apply() {
    if (writing === null) return;
    const parsed = parseWritten(writing);
    if (typeof parsed === "string") {
      setError(parsed);
      return;
    }
    const writtenChapters = parseWrittenChapters(writing);
    if (typeof writtenChapters === "string") {
      setError(writtenChapters);
      return;
    }
    setApplying(true);
    let err = await onApply(parsed);
    // the chapters go through PUT /chapters, only when they changed
    if (!err && writtenChapters && chapters && !sameData(writtenChapters, editsOfView(chapters))) {
      err = onApplyChapters
        ? await onApplyChapters(writtenChapters)
        : (chapters.note ?? "chapters are read only");
    }
    setApplying(false);
    if (err) {
      setError(err);
      return;
    }
    setWriting(null);
    setError(null);
  }

  return (
    <section className="surface-elevated space-y-3 rounded-lg p-4">
      <header className="flex items-center gap-2">
        <button
          type="button"
          className="font-mono text-xs uppercase tracking-wider text-text-muted hover:text-text-primary"
          aria-expanded={open || writing !== null}
          onClick={() => setOpen((o) => !o)}
        >
          {writing !== null ? "storyboard · writing" : `storyboard ${open ? "▾" : "▸"}`}
        </button>
        <div className="ml-auto flex gap-1">
          {writing === null ? (
            <Button
              size="sm"
              disabled={!storyboard}
              onClick={() => {
                if (!storyboard) return;
                setWriting(shownJson(storyboard, hook, clips, chapters));
                setError(null);
              }}
            >
              write
            </Button>
          ) : (
            <>
              <Button size="sm" variant="primary" disabled={applying} onClick={() => void apply()}>
                apply
              </Button>
              <Button
                size="sm"
                onClick={() => {
                  setWriting(null);
                  setError(null);
                }}
              >
                cancel
              </Button>
            </>
          )}
        </div>
      </header>

      {writing !== null ? (
        <>
          <p className="font-mono text-xs text-text-dim">
            Only <code>hook.picks</code> and <code>chapters</code> are taken from what you write. A
            pick needs an existing chapter id (<code>at_s</code> is its place on the hook track,
            missing = after the previous one). <code>chapters</code> is round → edits:{" "}
            <code>start_s</code> / <code>end_s</code> seconds earlier / later than the chapter
            (negative = trimmed), <code>dropped</code>, or a split piece (<code>split_from</code>,{" "}
            <code>rec_split_s</code>). The rest is shown for reading.
          </p>
          <textarea
            value={writing}
            spellCheck={false}
            onChange={(e) => setWriting(e.target.value)}
            className="h-96 w-full resize-y rounded border border-warn bg-bg-base p-2 font-mono text-[10px] text-text-primary"
          />
          {error && <p className="font-mono text-xs text-danger">{error}</p>}
        </>
      ) : (
        <>
          {storyboard && (
            <ChapterList
              storyboard={storyboard}
              chapters={chapters}
              busy={applying}
              onAdd={add}
              onRestore={onRestore ? (r, id) => void restore(r, id) : undefined}
            />
          )}
          {error && <p className="font-mono text-xs text-danger">{error}</p>}
          {open && (
            <>
              <p className="font-mono text-xs text-text-dim">
                The whole video as data: the hook clips with their place on the track, every game
                and chapter. Read-only until you press write. Click a hook clip on the timeline for
                its own panel.
              </p>
              {storyboard ? (
                <pre className="max-h-96 overflow-auto rounded bg-bg-base p-2 font-mono text-[10px] text-text-muted">
                  {shownJson(storyboard, hook, clips, chapters)}
                </pre>
              ) : (
                <p className="font-mono text-xs text-text-dim">loading…</p>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}

/**
 * Every game's chapters (game clock); a play chapter outside the hook can
 * be added. With the chapter view: one line per piece (split pieces too)
 * with its window as edited and what changed ("starts 2 s earlier · ends
 * 3.5 s sooner"); a dropped one struck through with "restore".
 */
function ChapterList({
  storyboard,
  chapters,
  busy,
  onAdd,
  onRestore,
}: {
  storyboard: Storyboard;
  chapters?: ChaptersView;
  busy: boolean;
  onAdd: (chapterId: string, len: number) => void;
  onRestore?: (round: string, pieceId: string) => void;
}) {
  const changes = new Map(
    (chapters ? chapterChanges(chapters) : []).map((c) => [`${c.round}\n${c.id}`, c.text]),
  );
  return (
    <div className="space-y-2">
      {chapters?.note && (
        <p className="font-mono text-xs text-text-dim">chapters: {chapters.note}</p>
      )}
      {storyboard.games.map((g) => {
        const byId = new Map(g.chapters.map((c) => [c.id, c]));
        const pieces = chapters?.games.find((cg) => cg.round === g.round)?.pieces;
        return (
          <div key={g.round}>
            <p className="font-mono text-[10px] uppercase tracking-wider text-text-muted">
              {g.label}
            </p>
            <ul className="space-y-0.5">
              {pieces
                ? pieces.map((p) => {
                    const c = p.id === p.parent_id ? byId.get(p.id) : undefined;
                    const change = changes.get(`${g.round}\n${p.id}`);
                    return (
                      <li key={p.id} className="font-mono text-xs">
                        <div className="flex items-center gap-2">
                          <span className="w-24 shrink-0 text-text-dim">
                            {clock(p.rec_start_s - g.offset_s)}–{clock(p.rec_end_s - g.offset_s)}
                          </span>
                          <span
                            className={cn(
                              "truncate",
                              p.dropped ? "text-text-dim line-through" : "text-text-primary",
                            )}
                          >
                            {p.title}
                          </span>
                          {p.dropped ? (
                            onRestore && (
                              <Button
                                size="sm"
                                className="ml-auto shrink-0"
                                disabled={busy}
                                onClick={() => onRestore(g.round, p.id)}
                              >
                                restore
                              </Button>
                            )
                          ) : p.in_hook || c?.in_hook ? (
                            <span className="ml-auto shrink-0 text-text-dim">in the hook</span>
                          ) : (
                            c?.has_hook_window &&
                            c.hook_len_s !== null && (
                              <Button
                                size="sm"
                                className="ml-auto shrink-0"
                                disabled={busy}
                                onClick={() => onAdd(c.id, c.hook_len_s ?? 0)}
                              >
                                add to the hook
                              </Button>
                            )
                          )}
                        </div>
                        {change && <p className="pl-[6.5rem] text-[10px] text-warn">{change}</p>}
                      </li>
                    );
                  })
                : g.chapters.map((c) => (
                    <li key={c.id} className="flex items-center gap-2 font-mono text-xs">
                      <span className="w-24 shrink-0 text-text-dim">
                        {clock(c.game_start_s)}–{clock(c.game_end_s)}
                      </span>
                      <span className="truncate text-text-primary">{c.title}</span>
                      {c.in_hook ? (
                        <span className="ml-auto shrink-0 text-text-dim">in the hook</span>
                      ) : (
                        c.has_hook_window &&
                        c.hook_len_s !== null && (
                          <Button
                            size="sm"
                            className="ml-auto shrink-0"
                            disabled={busy}
                            onClick={() => onAdd(c.id, c.hook_len_s ?? 0)}
                          >
                            add to the hook
                          </Button>
                        )
                      )}
                    </li>
                  ))}
            </ul>
          </div>
        );
      })}
    </div>
  );
}
