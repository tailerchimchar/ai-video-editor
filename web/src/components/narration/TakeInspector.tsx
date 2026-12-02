import { useEffect, useRef } from "react";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { useDebouncedDraft } from "@/hooks/useDebouncedDraft";
import { usePlayhead } from "@/hooks/usePlayhead";
import { blocksBrowser, editKeyOf } from "@/lib/editKeys";
import { OVER_REMOVED_NOTE, canSplitAt, effectiveEnd, effectiveStart } from "@/lib/takeEdits";
import { mmss } from "@/lib/time";
import type { Take, TakeEdit } from "@/types/narration";
import { SliderRow } from "./SliderRow";

interface TakeInspectorProps {
  take: Take;
  /** Over footage the re-join removed (`SessionView.over_removed`). */
  overRemoved?: boolean;
  /** The playhead is read here (every frame while playing), not in the page. */
  video: HTMLVideoElement | null;
  onEdit: (edit: TakeEdit) => void;
  /** Seek to the take's start and play. */
  onPlay: () => void;
  onSplit: (atS: number) => void;
  onDelete: () => void;
  /** Escape: drop the selection. */
  onDeselect: () => void;
  /** Split or delete in flight. */
  busy: boolean;
}

const GAIN_SAVE_DELAY_MS = 300;

export const decibels = (gain: number) => {
  const db = 20 * Math.log10(gain);
  return `${db >= 0 ? "+" : "−"}${Math.abs(db).toFixed(1)} dB`;
};

/**
 * The selected take: span, gain, mute, split at the playhead, its nudge
 * (with reset) and delete. Mount it keyed by the take id. S / Ctrl+S
 * splits at the playhead like the other lanes, Escape deselects; Delete
 * stays a button (a removed take cannot be undone).
 */
export function TakeInspector({
  take,
  overRemoved = false,
  video,
  onEdit,
  onPlay,
  onSplit,
  onDelete,
  onDeselect,
  busy,
}: TakeInspectorProps) {
  const playheadS = usePlayhead(video);
  const [gain, setGain] = useDebouncedDraft(
    take.gain,
    (g) => onEdit({ gain: g }),
    GAIN_SAVE_DELAY_MS,
  );
  const start = effectiveStart(take);
  const end = effectiveEnd(take);
  const canSplit = canSplitAt(take, playheadS);
  const offset = take.offset_s;

  // Keys read the latest values through a ref; the listener is added once.
  const live = useRef({ canSplit, busy, playheadS, onSplit, onDeselect });
  live.current = { canSplit, busy, playheadS, onSplit, onDeselect };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const l = live.current;
      if (blocksBrowser(e)) e.preventDefault(); // never the browser's save dialog
      const action = editKeyOf(e, false);
      if (action === "split") {
        e.preventDefault();
        if (l.canSplit && !l.busy) l.onSplit(l.playheadS);
      } else if (action === "escape") {
        l.onDeselect();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <section className="surface-elevated space-y-4 rounded-lg p-4">
      <header className="flex items-center gap-2">
        <h2 className="font-mono text-xs uppercase tracking-wider text-text-muted">take</h2>
        <span className="font-mono text-xs text-text-primary">
          {mmss(start)} → {mmss(end)}
        </span>
        <span className="font-mono text-xs text-text-dim">{take.duration_s.toFixed(1)} s</span>
        <span className="ml-auto flex gap-1">
          {take.has_camera && <Badge tone="success">camera</Badge>}
          {take.muted && <Badge tone="muted">muted</Badge>}
        </span>
      </header>

      {overRemoved && <p className="text-xs text-danger">{OVER_REMOVED_NOTE}</p>}

      <SliderRow
        label="gain"
        value={gain}
        min={0.05}
        max={2}
        step={0.05}
        format={decibels}
        onChange={setGain}
      />

      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={!video} onClick={onPlay}>
          play from here
        </Button>
        <Button
          size="sm"
          variant={take.muted ? "primary" : "ghost"}
          onClick={() => onEdit({ muted: !take.muted })}
        >
          {take.muted ? "unmute" : "mute"}
        </Button>
        <Button
          size="sm"
          disabled={!canSplit || busy}
          title={
            canSplit ? "S also splits" : "move the playhead inside the take (0.3 s from either end)"
          }
          onClick={() => onSplit(playheadS)}
        >
          split at playhead
        </Button>
        <Button size="sm" variant="danger" disabled={busy} onClick={onDelete} className="ml-auto">
          delete
        </Button>
      </div>

      <div className="flex items-center gap-3 font-mono text-xs text-text-muted">
        <span className="whitespace-nowrap">
          nudge{" "}
          <span className="text-text-primary">
            {offset >= 0 ? "+" : "−"}
            {Math.abs(offset).toFixed(2)} s
          </span>
        </span>
        <Button size="sm" disabled={offset === 0} onClick={() => onEdit({ offset_s: 0 })}>
          reset
        </Button>
      </div>
      <p className="font-mono text-xs text-text-dim">
        Drag the block to nudge it (±3 s), its edges to trim.
      </p>
    </section>
  );
}
