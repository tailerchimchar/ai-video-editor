import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { useDebouncedDraft } from "@/hooks/useDebouncedDraft";
import { usePlayhead } from "@/hooks/usePlayhead";
import { newRegionId, splitRegion, toggleMute } from "@/lib/regions";
import { mmss } from "@/lib/time";
import type { GameAudioRegion } from "@/types/narration";
import { SliderRow } from "./SliderRow";

interface RegionInspectorProps {
  region: GameAudioRegion;
  /** Every region: a change replaces the list (one undo step). */
  regions: GameAudioRegion[];
  video: HTMLVideoElement | null;
  onChange: (regions: GameAudioRegion[]) => void;
  onDeselect: () => void;
}

const LEVEL_SAVE_DELAY_MS = 300;
const percent = (v: number) => `${Math.round(v * 100)}%`;

/**
 * The selected game-audio region: span, level, mute (the level is kept),
 * split at the playhead and delete. Mount it keyed by the region id. The
 * keys (S, Delete, Escape) live on the lane; this panel is the buttons.
 */
export function RegionInspector({ region, regions, video, onChange, onDeselect }: RegionInspectorProps) {
  const playheadS = usePlayhead(video);
  const [level, setLevel] = useDebouncedDraft(
    region.level,
    (v) => onChange(regions.map((g) => (g.id === region.id ? { ...g, level: v } : g))),
    LEVEL_SAVE_DELAY_MS,
  );
  const split = splitRegion(regions, region.id, playheadS, newRegionId);
  const lengthS = region.end_s - region.start_s;

  return (
    <section className="surface-elevated space-y-4 rounded-lg p-4">
      <header className="flex items-center gap-2">
        <h2 className="font-mono text-xs uppercase tracking-wider text-text-muted">game audio</h2>
        <span className="font-mono text-xs text-text-primary">
          {mmss(region.start_s)} → {mmss(region.end_s)}
        </span>
        <span className="font-mono text-xs text-text-dim">{lengthS.toFixed(1)} s</span>
        <span className="ml-auto flex gap-1">{region.muted && <Badge tone="muted">muted</Badge>}</span>
      </header>

      <SliderRow label="level" value={level} min={0} max={2} step={0.05} format={percent} onChange={setLevel} />

      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          variant={region.muted ? "primary" : "ghost"}
          onClick={() => onChange(toggleMute(regions, region.id))}
        >
          {region.muted ? "unmute" : "mute"}
        </Button>
        <Button
          size="sm"
          disabled={!split}
          title={split ? "S also splits" : "move the playhead inside the region"}
          onClick={() => split && onChange(split)}
        >
          split at playhead
        </Button>
        <Button
          size="sm"
          variant="danger"
          className="ml-auto"
          onClick={() => {
            onChange(regions.filter((g) => g.id !== region.id));
            onDeselect();
          }}
        >
          delete
        </Button>
      </div>
      <p className="font-mono text-xs text-text-dim">
        Drag the region's edges to resize it; click it on the lane for the next level.
      </p>
    </section>
  );
}
