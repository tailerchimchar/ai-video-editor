import {
  memo,
  useEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent,
  type ReactNode,
} from "react";
import type { Segment } from "@/lib/bodyPreview";
import { withOffsets } from "@/lib/bodyPreview";
import {
  bodyLayout,
  chaptersView,
  clampChapter,
  ERR_OUTSIDE,
  NOTE_ENDING,
  NOTE_OPENING,
  NOTE_RENDERS_ON_APPLY,
  type BodyLayout,
  type BodySpan,
} from "@/lib/chapterEdits";
import { cn } from "@/lib/cn";
import { blocksBrowser, editKeyOf } from "@/lib/editKeys";
import { offsetsText } from "@/lib/hookTrack";
import { pxToS, sToPx, type Viewport } from "@/lib/timeline";
import type { ChapterRules } from "@/hooks/useChapterEdits";
import type { ChaptersView, Marker } from "@/types/narration";
import { LANE_HEIGHT, laneX } from "./lane";
import { groups, MarkerRow } from "./MarkersLane";

/** What the page hands the timeline for the CHAPTERS lane. */
export interface ChapterTrackProps {
  /** The chapter view shown (optimistic while a save is on its way). */
  chapters: ChaptersView;
  /** `bodyLayout(chapters, mp4 length)` and its `bodySegments`. */
  lay: BodyLayout;
  segs: Segment[];
  /** The rules (null = read only: a v2 map). */
  rules: ChapterRules | null;
  /** Length of the mp4 as rendered (for the draft's layout). */
  videoS: number;
  selectedId: string | null;
  onSelect: (pieceId: string | null) => void;
  /** Each resolves to the refusal / error message, or null. */
  onTrim: (round: string, pieceId: string, startS: number, endS: number) => Promise<string | null>;
  onDrop: (round: string, pieceId: string) => Promise<string | null>;
  onSplit: (round: string, pieceId: string, recT: number) => Promise<string | null>;
  /** A short message under the timeline (null clears it). */
  onNote: (message: string | null) => void;
  /** Seek to a lane second (body seconds, before the hook's shift). */
  onSeekBody: (s: number) => void;
  /** The playhead in body seconds (null in trimmed-away footage). */
  playheadBodyS: () => number | null;
  /** The lane second of the hold the player is in, else null. */
  holdLaneS: number | null;
}

interface ChaptersLaneProps extends ChapterTrackProps {
  viewport: Viewport;
  /** Body seconds → lane seconds: the hook's shift. */
  offsetS: number;
  /** Game starts, inserts and cues already placed on the lane (the row under the blocks). */
  subMarkers: Marker[];
  /** While recording: no pointer, no keys. */
  disabled: boolean;
  /** The video frames, drawn under the blocks (one lane, like an editor's video track). */
  frames?: ReactNode;
  /** A fixed cold open (`story-join --intro`) at 0:00, lane seconds; not editable here. */
  intro?: { endS: number; name: string } | null;
}

const EDGE_PX = 10;
const PAD_Y = 3;
const ROW_H = 16;
const BLOCK_H = LANE_HEIGHT.chapters - ROW_H - PAD_Y * 2;
/** Behind a block's title so it reads over the frames. */
const LABEL_BG = "rgba(0, 0, 0, 0.6)";
const HATCH = "repeating-linear-gradient(135deg, var(--warn) 0 2px, transparent 2px 7px)";

interface Draft {
  lay: BodyLayout;
  /** The protected edge refusing the drag, shown with a lock. */
  lock: { id: string; edge: "start" | "end" } | null;
}

function LockIcon() {
  return (
    <svg viewBox="0 0 12 12" width="10" height="10" aria-hidden className="fill-current">
      <rect x="2" y="5" width="8" height="6" rx="1" />
      <path d="M4 5V3.5a2 2 0 0 1 4 0V5" fill="none" stroke="currentColor" strokeWidth="1.3" />
    </svg>
  );
}

/**
 * The CHAPTERS lane (v3 join map): one block per kept chapter piece, laid
 * out as the video will render (`bodyLayout`, D20 ripple). Drag an edge =
 * trim / extend (0.1 s steps, Shift 0.5 s; a local draft until release,
 * then one save); the opening's start and the ending's end only move
 * outward (a lock and the note on an inward drag). Click = select + seek.
 * Keys (selected chapter): Delete / Backspace drop, Escape deselect, Ctrl+S
 * split at the playhead; undo / redo are the page's (one history with the
 * hook; plain S splits too). The video frames sit under the blocks.
 * Kill / death ticks inside; orange outline = not rendered yet;
 * hatched = footage the mp4 does not have ("renders on apply"). Under the
 * blocks: game starts, inserts and cues.
 */
export const ChaptersLane = memo(function ChaptersLane(props: ChaptersLaneProps) {
  const { viewport: vp, offsetS, chapters, rules, selectedId } = props;
  const [draft, setDraft] = useState<Draft | null>(null);
  const laneRef = useRef<HTMLDivElement>(null);
  const lay = draft?.lay ?? props.lay;
  const rows = useMemo(() => groups(props.subMarkers), [props.subMarkers]);

  // Keys read the latest props through a ref; the listener is added once.
  const live = useRef(props);
  live.current = props;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const p = live.current;
      if (blocksBrowser(e)) e.preventDefault(); // never the browser's save dialog
      const action = editKeyOf(e, p.disabled);
      if (!action || !p.selectedId || !p.rules) return;
      const span = spanOf(p.lay, p.selectedId);
      if (!span) return;
      const { round, id } = span.piece;
      if (action === "escape") {
        p.onSelect(null);
      } else if (action === "delete") {
        e.preventDefault();
        void p.onDrop(round, id).then((err) => {
          p.onNote(err);
          if (!err) p.onSelect(null);
        });
      } else if (action === "split") {
        const b = p.playheadBodyS();
        if (b === null || b < span.vs || b >= span.ve) {
          p.onNote(ERR_OUTSIDE);
          return;
        }
        const recT = span.piece.rec_start_s + (b - span.vs);
        void p.onSplit(round, id, recT).then((err) => p.onNote(err));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  function bodyS(e: { clientX: number }): number {
    const el = laneRef.current;
    return el ? Math.max(0, pxToS(vp, laneX(e, el)) - offsetS) : 0;
  }

  function startTrim(e: PointerEvent, span: BodySpan, edge: "start" | "end") {
    if (e.button !== 0 || !rules) return;
    e.preventDefault();
    e.stopPropagation();
    const p = span.piece;
    const file = rules.file();
    const current = file.chapters ?? {};
    const x0 = e.clientX;
    let last: [number, number] | null = null;
    props.onSelect(p.id);
    const move = (ev: globalThis.PointerEvent) => {
      const ds = (ev.clientX - x0) / vp.pxPerS;
      const step = ev.shiftKey ? 0.5 : 0.1;
      const snap = (x: number) => Math.round(x / step) * step;
      const want: [number, number] =
        edge === "start" ? [snap(p.start_s - ds), p.end_s] : [p.start_s, snap(p.end_s + ds)];
      let s: number;
      let en: number;
      let notes: string[];
      try {
        [s, en, notes] = clampChapter(
          rules.jm,
          file,
          p.round,
          p.id,
          want[0],
          want[1],
          edge === "start" ? "end" : "start",
        );
      } catch (err) {
        props.onNote(err instanceof Error ? err.message : String(err));
        return;
      }
      last = [s, en];
      const locked =
        (edge === "start" && notes.includes(NOTE_OPENING)) ||
        (edge === "end" && notes.includes(NOTE_ENDING));
      props.onNote(notes.length ? notes.join(" · ") : null);
      const view = {
        ...chaptersView(rules.jm, rules.file(withOffsets(current, p.round, p.id, s, en))),
        stale_edits: chapters.stale_edits,
      };
      setDraft({
        lay: bodyLayout(view, props.videoS),
        lock: locked ? { id: p.id, edge } : null,
      });
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      setDraft(null);
      const done = last;
      if (done && (done[0] !== p.start_s || done[1] !== p.end_s)) {
        void props.onTrim(p.round, p.id, done[0], done[1]).then((err) => {
          if (err) props.onNote(err);
        });
      }
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  }

  const x = (s: number) => sToPx(vp, s + offsetS);
  const inView = (vs: number, ve: number) => x(ve) >= 0 && x(vs) <= vp.widthPx;
  const spans = lay.games.flatMap((g) => g.pieces);

  return (
    <div
      ref={laneRef}
      className="relative cursor-pointer overflow-hidden border-b border-border"
      style={{ height: LANE_HEIGHT.chapters }}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        props.onSelect(null);
        props.onSeekBody(bodyS(e));
      }}
    >
      {props.frames && (
        <div
          className="pointer-events-none absolute left-0 right-0"
          style={{ top: PAD_Y, height: BLOCK_H }}
        >
          {props.frames}
        </div>
      )}
      {props.intro && inView(-offsetS, props.intro.endS - offsetS) && (
        <div
          title={`intro: ${props.intro.name} · a finished video, edited outside this page`}
          className="absolute flex items-start gap-1 overflow-hidden whitespace-nowrap rounded-sm border border-border-strong px-1.5 font-mono text-[10px] text-text-primary"
          style={{
            left: x(-offsetS),
            width: Math.max(4, props.intro.endS * vp.pxPerS - 1),
            top: PAD_Y,
            height: BLOCK_H,
            lineHeight: "16px",
          }}
        >
          <span
            className="mt-0.5 flex items-center gap-1 rounded-sm px-1"
            style={{ background: LABEL_BG }}
          >
            <LockIcon />
            intro
          </span>
        </div>
      )}
      {spans.map((span) => {
        if (!inView(span.vs, span.ve)) return null;
        const p = span.piece;
        const left = x(span.vs);
        const width = Math.max(4, (span.ve - span.vs) * vp.pxPerS - 1);
        const selected = p.id === selectedId;
        const edge = Math.min(EDGE_PX, width / 3);
        const delta = offsetsText(p.start_s, p.end_s, " · ");
        const lock = draft?.lock?.id === p.id ? draft.lock.edge : null;
        return (
          <div key={p.id}>
            <div
              title={`${p.title}${p.in_hook ? " · in the hook" : ""}${
                rules ? " · drag the edges to trim or extend" : ""
              }`}
              className={cn(
                "absolute touch-none overflow-hidden whitespace-nowrap rounded-sm border px-1.5 font-mono text-[10px] text-text-primary",
                !props.frames && "bg-bg-elevated",
                p.pending ? "border-warn" : "border-border-strong",
                selected && "z-10 outline outline-1 outline-text-primary",
              )}
              style={{ left, width, top: PAD_Y, height: BLOCK_H, lineHeight: "16px" }}
              onPointerDown={(e) => {
                if (e.button !== 0) return;
                e.stopPropagation();
                props.onSelect(p.id);
                props.onSeekBody(bodyS(e));
              }}
            >
              {span.hatched.map((h) => (
                <span
                  key={`${h.vs}`}
                  title={NOTE_RENDERS_ON_APPLY}
                  className="pointer-events-none absolute bottom-0 top-0 flex items-end justify-center overflow-hidden text-[9px] text-warn opacity-80"
                  style={{
                    left: (h.vs - span.vs) * vp.pxPerS,
                    width: Math.max(2, (h.ve - h.vs) * vp.pxPerS),
                    backgroundImage: HATCH,
                  }}
                >
                  {(h.ve - h.vs) * vp.pxPerS > 90 ? (
                    <span className="bg-bg-elevated px-0.5">{NOTE_RENDERS_ON_APPLY}</span>
                  ) : null}
                </span>
              ))}
              <span
                className="pointer-events-none relative rounded-sm px-1"
                style={props.frames ? { background: LABEL_BG } : undefined}
              >
                {p.title}
              </span>
              {delta && (
                <span
                  className="pointer-events-none absolute bottom-0.5 right-1.5 rounded-sm px-0.5 text-warn"
                  style={props.frames ? { background: LABEL_BG } : undefined}
                >
                  {delta}
                </span>
              )}
              {p.events.map((ev, i) => {
                const at = ev.rec_s - p.rec_start_s;
                if (at < 0 || at > span.ve - span.vs) return null;
                return (
                  <span
                    key={i}
                    title={ev.kind}
                    className={cn(
                      "pointer-events-none absolute bottom-0 w-0.5",
                      ev.kind === "death" ? "bg-danger" : "bg-success",
                    )}
                    style={{ left: at * vp.pxPerS - 1, height: 9 }}
                  />
                );
              })}
            </div>
            {rules &&
              (["start", "end"] as const).map((side) => {
                const isProtected = side === "start" ? p.protect_start : p.protect_end;
                return (
                  <div
                    key={side}
                    title={
                      isProtected
                        ? side === "start"
                          ? `${NOTE_OPENING} (extend earlier only)`
                          : `${NOTE_ENDING} (extend later only)`
                        : side === "start"
                          ? "drag to trim or extend the start"
                          : "drag to trim or extend the end"
                    }
                    className="absolute z-20 flex cursor-ew-resize touch-none items-center justify-center text-warn"
                    style={{
                      left: side === "start" ? left : left + width - edge,
                      width: edge,
                      top: PAD_Y,
                      height: BLOCK_H,
                    }}
                    onPointerDown={(e) => startTrim(e, span, side)}
                  >
                    {lock === side && <LockIcon />}
                  </div>
                );
              })}
          </div>
        );
      })}

      {props.holdLaneS !== null && (
        <div
          className="pointer-events-none absolute z-30 font-mono text-[9px] text-warn"
          style={{ left: x(props.holdLaneS) + 3, top: PAD_Y + BLOCK_H - 12 }}
        >
          holding · {NOTE_RENDERS_ON_APPLY}
        </div>
      )}

      <MarkerRow
        view={vp}
        row={rows}
        top={LANE_HEIGHT.chapters - ROW_H}
        height={ROW_H}
        shiftS={offsetS}
        onSeek={props.onSeekBody}
      />
    </div>
  );
});

function spanOf(lay: BodyLayout, pieceId: string): BodySpan | undefined {
  for (const g of lay.games) {
    const s = g.pieces.find((x) => x.piece.id === pieceId);
    if (s) return s;
  }
  return undefined;
}
