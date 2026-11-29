import { memo, useMemo } from "react";
import { cn } from "@/lib/cn";
import { mmss } from "@/lib/time";
import { pxToS, sToPx, type Viewport } from "@/lib/timeline";
import type { Marker } from "@/types/narration";
import { LANE_HEIGHT, laneX } from "./lane";

interface MarkersLaneProps {
  view: Viewport;
  /** Already placed on the timeline; `shiftS` is how far they slid (a click seeks back by it). */
  markers: Marker[];
  shiftS?: number;
  onSeek: (s: number) => void;
}

/** Markers at one second of one row, shown as a single tick. */
export interface Group {
  atS: number;
  kind: Marker["kind"];
  labels: string[];
}

const KIND_STYLE: Record<Marker["kind"], string> = {
  game: "border-accent text-accent",
  chapter: "border-text-muted text-text-muted",
  insert: "border-dashed border-text-muted text-text-muted",
  cue: "border-text-dim text-text-dim",
};
/** Which kind styles a merged tick: the first present in this order. */
const KIND_RANK: Marker["kind"][] = ["game", "chapter", "insert", "cue"];
const SAME_S = 0.05;

/** Sort and merge the markers that share a second (e.g. a game start and its chapter). */
export function groups(markers: Marker[]): Group[] {
  const out: Group[] = [];
  for (const m of [...markers].sort((a, b) => a.at_s - b.at_s)) {
    const last = out[out.length - 1];
    if (last && m.at_s - last.atS < SAME_S) {
      last.labels.push(m.label);
      if (KIND_RANK.indexOf(m.kind) < KIND_RANK.indexOf(last.kind)) last.kind = m.kind;
    } else {
      out.push({ atS: m.at_s, kind: m.kind, labels: [m.label] });
    }
  }
  return out;
}

interface MarkerRowProps {
  view: Viewport;
  row: Group[];
  top: number;
  height: number;
  shiftS: number;
  onSeek: (s: number) => void;
}

/** One row of merged marker labels; a label is cut where the next one starts. */
export function MarkerRow({ view, row, top, height, shiftS, onSeek }: MarkerRowProps) {
  return (
    <>
      {row.map((g, i) => {
        const x = sToPx(view, g.atS);
        const next = row[i + 1];
        const nextX = next ? sToPx(view, next.atS) : view.widthPx;
        if (x > view.widthPx || nextX < 0) return null;
        return (
          <button
            key={`${top}-${g.atS}`}
            type="button"
            title={`${mmss(g.atS - shiftS)} · ${g.labels.join(" · ")}`}
            className={cn(
              "absolute truncate border-l pl-1 text-left font-mono text-[10px] hover:text-text-primary",
              KIND_STYLE[g.kind],
            )}
            style={{
              left: x,
              top,
              height,
              lineHeight: `${height}px`,
              maxWidth: Math.max(3, nextX - x - 2),
            }}
            onPointerDown={(e) => {
              e.stopPropagation();
              onSeek(g.atS - shiftS);
            }}
          >
            {g.labels.join(" · ")}
          </button>
        );
      })}
    </>
  );
}

/**
 * Two rows: chapters, game starts and inserts on top, cues below. Each
 * label is cut where the next one in its row starts (full text in the
 * tooltip). Click a marker or the lane = seek. (With editable chapters the
 * CHAPTERS lane takes this place: `ChaptersLane`.)
 */
export const MarkersLane = memo(function MarkersLane({
  view,
  markers,
  shiftS = 0,
  onSeek,
}: MarkersLaneProps) {
  const rows = useMemo(
    () => [
      groups(markers.filter((m) => m.kind !== "cue")),
      groups(markers.filter((m) => m.kind === "cue")),
    ],
    [markers],
  );
  const rowH = LANE_HEIGHT.markers / 2;

  return (
    <div
      className="relative cursor-pointer overflow-hidden border-b border-border"
      style={{ height: LANE_HEIGHT.markers }}
      onPointerDown={(e) => onSeek(Math.max(0, pxToS(view, laneX(e, e.currentTarget)) - shiftS))}
    >
      {rows.map((row, r) => (
        <MarkerRow
          key={r}
          view={view}
          row={row}
          top={r * rowH}
          height={rowH}
          shiftS={shiftS}
          onSeek={onSeek}
        />
      ))}
    </div>
  );
});
