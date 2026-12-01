import { memo } from "react";
import { cn } from "@/lib/cn";
import { SFX, type SfxCue } from "@/lib/sfxCues";
import { mmss } from "@/lib/time";
import { pxToS, sToPx, type Viewport } from "@/lib/timeline";
import { LANE_HEIGHT, laneX } from "./lane";

interface SfxLaneProps {
  view: Viewport;
  /** Lane seconds (`lib/sfxCues.ts`). */
  cues: SfxCue[];
  /** Seek to a lane second. */
  onSeek: (s: number) => void;
}

/** A label needs this much room before the next cue. */
const LABEL_PX = 56;

/**
 * The SFX lane: one tick per sound effect the render adds (ka-ching on kills,
 * death sting, whoosh into a game), labelled when there is room; the
 * tooltip always names it. Read only: the effects follow the chapters.
 * Click = seek.
 */
export const SfxLane = memo(function SfxLane({ view, cues, onSeek }: SfxLaneProps) {
  const height = LANE_HEIGHT.sfx;
  const xs = cues.map((c) => sToPx(view, c.at_s));
  return (
    <div
      className="relative cursor-pointer overflow-hidden border-b border-border"
      style={{ height }}
      onPointerDown={(e) => {
        if (e.button === 0) onSeek(Math.max(0, pxToS(view, laneX(e, e.currentTarget))));
      }}
    >
      {cues.map((c, i) => {
        const x = xs[i]!;
        if (x < -LABEL_PX || x > view.widthPx) return null;
        const sfx = SFX[c.kind] ?? { label: c.kind, color: "bg-text-dim" };
        const room = (xs[i + 1] ?? Infinity) - x;
        return (
          <div
            key={`${c.kind}-${c.at_s}`}
            title={`${sfx.label} at ${mmss(c.at_s)}`}
            className="absolute top-0 flex items-center"
            style={{ left: x - 1, height }}
          >
            <span className={cn("h-full w-0.5", sfx.color)} />
            {room >= LABEL_PX && (
              <span className="ml-1 whitespace-nowrap font-mono text-[9px] text-text-muted">
                {sfx.label}
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
});
