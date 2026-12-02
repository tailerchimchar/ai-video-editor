import { memo, useRef, useState, type PointerEvent } from "react";
import { cn } from "@/lib/cn";
import { SFX } from "@/lib/sfxCues";
import { mmss } from "@/lib/time";
import { pxToS, sToPx, type Viewport } from "@/lib/timeline";
import type { SfxCue } from "@/types/narration";
import { LANE_HEIGHT, laneX } from "./lane";

interface SfxLaneProps {
  view: Viewport;
  /** The cues, in lane seconds. */
  cues: SfxCue[];
  /** Narration mode: select and drag; baked: ticks only. */
  editable: boolean;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  /** A tick dragged to a new second (released). */
  onMove: (id: string, atS: number) => void;
  /** Seek to a lane second. */
  onSeek: (s: number) => void;
  /** Cues whose footage the re-join removed: drawn red. */
  overRemoved?: ReadonlySet<string>;
  disabled?: boolean;
}

/** A label needs this much room before the next cue. */
const LABEL_PX = 56;
const DRAG_THRESHOLD_PX = 3;

interface Drag {
  id: string;
  x0: number;
  moved: boolean;
}

/**
 * The SFX lane: one tick per sound effect, labelled when there is room; the
 * tooltip always names it. Baked mode (the sounds are in the video): read
 * only, the effects follow the chapters, click = seek. Narration mode: click
 * a tick = select, drag it = move, click the empty lane = deselect + seek;
 * the keys (Delete, Ctrl+C / Ctrl+V, Escape) live in the page.
 */
export const SfxLane = memo(function SfxLane(props: SfxLaneProps) {
  const { view, cues, editable, selectedId, overRemoved } = props;
  const height = LANE_HEIGHT.sfx;
  const dragRef = useRef<Drag | null>(null);
  const [draft, setDraft] = useState<{ id: string; atS: number } | null>(null);
  const shown = draft ? cues.map((c) => (c.id === draft.id ? { ...c, at_s: draft.atS } : c)) : cues;
  const sortedShown = draft ? [...shown].sort((a, b) => a.at_s - b.at_s) : shown;
  const xs = sortedShown.map((c) => sToPx(view, c.at_s));

  function onPointerDown(e: PointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return;
    const id = (e.target as HTMLElement).closest<HTMLElement>("[data-cue-id]")?.dataset.cueId;
    if (!id || !editable) {
      if (!id) {
        if (editable) props.onSelect(null);
        props.onSeek(Math.max(0, pxToS(view, laneX(e, e.currentTarget))));
      } else {
        props.onSeek(Math.max(0, pxToS(view, laneX(e, e.currentTarget))));
      }
      return;
    }
    e.currentTarget.setPointerCapture(e.pointerId);
    dragRef.current = { id, x0: e.clientX, moved: false };
  }

  function onPointerMove(e: PointerEvent<HTMLDivElement>) {
    const d = dragRef.current;
    if (!d) return;
    if (!d.moved && Math.abs(e.clientX - d.x0) < DRAG_THRESHOLD_PX) return;
    d.moved = true;
    setDraft({ id: d.id, atS: Math.max(0, pxToS(view, laneX(e, e.currentTarget))) });
  }

  function onPointerUp(e: PointerEvent<HTMLDivElement>) {
    const d = dragRef.current;
    dragRef.current = null;
    if (!d) return;
    if (d.moved) {
      setDraft(null);
      props.onSelect(d.id);
      props.onMove(d.id, Math.max(0, pxToS(view, laneX(e, e.currentTarget))));
      return;
    }
    props.onSelect(d.id);
  }

  return (
    <div
      className={cn(
        "relative overflow-hidden border-b border-border",
        editable ? "cursor-pointer touch-none" : "cursor-pointer",
      )}
      style={{ height }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={() => {
        dragRef.current = null;
        setDraft(null);
      }}
    >
      {sortedShown.map((c, i) => {
        const x = xs[i]!;
        if (x < -LABEL_PX || x > view.widthPx) return null;
        const sfx = SFX[c.kind] ?? { label: c.kind, color: "bg-text-dim" };
        const room = (xs[i + 1] ?? Infinity) - x;
        const selected = editable && c.id === selectedId;
        const gone = overRemoved?.has(c.id);
        const state = c.muted ? "muted" : `${Math.round(c.volume * 100)}%`;
        return (
          <div
            key={c.id}
            data-cue-id={c.id}
            title={`${sfx.label} at ${mmss(c.at_s)}${editable ? ` · ${state}` : ""}${gone ? " · footage removed" : ""}`}
            className={cn(
              "absolute top-0 flex items-center",
              c.muted && "opacity-40",
              selected && "z-10",
            )}
            style={{ left: x - (selected ? 3 : 1), height }}
          >
            <span
              className={cn(
                "h-full",
                selected ? "w-1.5 outline outline-1 outline-text-primary" : "w-0.5",
                gone ? "bg-danger" : sfx.color,
              )}
            />
            {room >= LABEL_PX && (
              <span
                className={cn(
                  "ml-1 whitespace-nowrap font-mono text-[9px]",
                  selected ? "text-text-primary" : "text-text-muted",
                )}
              >
                {sfx.label}
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
});
