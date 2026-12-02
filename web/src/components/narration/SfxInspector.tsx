import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { useDebouncedDraft } from "@/hooks/useDebouncedDraft";
import { SFX } from "@/lib/sfxCues";
import { mmss } from "@/lib/time";
import type { SfxCue, SfxSound } from "@/types/narration";
import { SliderRow } from "./SliderRow";
import { decibels } from "./TakeInspector";

interface SfxInspectorProps {
  cue: SfxCue;
  sound: SfxSound | undefined;
  /** The cue's footage was removed by the re-join. */
  overRemoved?: boolean;
  onEdit: (patch: Partial<Pick<SfxCue, "volume" | "muted">>) => void;
  onPlay: () => void;
  onDelete: () => void;
}

const VOLUME_SAVE_DELAY_MS = 300;

/**
 * The selected sound: its kind and second, volume (shown in dB like a take),
 * mute, play it alone, delete. Mount it keyed by the cue id; the keys
 * (Delete, Ctrl+C / Ctrl+V, Escape) live in the page.
 */
export function SfxInspector({ cue, sound, overRemoved, onEdit, onPlay, onDelete }: SfxInspectorProps) {
  const [volume, setVolume] = useDebouncedDraft(
    cue.volume,
    (v) => onEdit({ volume: v }),
    VOLUME_SAVE_DELAY_MS,
  );
  const label = sound?.label ?? SFX[cue.kind]?.label ?? cue.kind;

  return (
    <section className="surface-elevated space-y-4 rounded-lg p-4">
      <header className="flex items-center gap-2">
        <h2 className="font-mono text-xs uppercase tracking-wider text-text-muted">sfx</h2>
        <span className="font-mono text-xs text-text-primary">{label}</span>
        <span className="font-mono text-xs text-text-dim">at {mmss(cue.at_s)}</span>
        <span className="ml-auto flex gap-1">
          {cue.muted && <Badge tone="muted">muted</Badge>}
          {overRemoved && <Badge tone="danger">footage removed</Badge>}
        </span>
      </header>

      <SliderRow
        label="volume"
        value={volume}
        min={0.05}
        max={2}
        step={0.05}
        format={decibels}
        onChange={setVolume}
      />

      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={!sound} onClick={onPlay}>
          play
        </Button>
        <Button
          size="sm"
          variant={cue.muted ? "primary" : "ghost"}
          onClick={() => onEdit({ muted: !cue.muted })}
        >
          {cue.muted ? "unmute" : "mute"}
        </Button>
        <Button size="sm" variant="danger" className="ml-auto" onClick={onDelete}>
          delete
        </Button>
      </div>
      <p className="font-mono text-xs text-text-dim">
        Drag the tick to move it. Ctrl+C / Ctrl+V copies it to the playhead, Delete removes it.
      </p>
    </section>
  );
}

interface SfxAddRowProps {
  library: SfxSound[] | undefined;
  onAdd: (sound: SfxSound) => void;
  onReset?: () => void;
}

/** "add at playhead": one button per library sound; reset = the render's sounds again. */
export function SfxAddRow({ library, onAdd, onReset }: SfxAddRowProps) {
  return (
    <section className="surface-elevated space-y-2 rounded-lg p-4">
      <div className="flex flex-wrap items-center gap-2 font-mono text-xs text-text-muted">
        <span>add at playhead:</span>
        {(library ?? []).map((s) => (
          <Button key={s.kind} size="sm" onClick={() => onAdd(s)}>
            {s.label}
          </Button>
        ))}
        {!library?.length && <span className="text-text-dim">no sounds in the library</span>}
        {onReset && (
          <Button size="sm" className="ml-auto" onClick={onReset}>
            reset to the render's
          </Button>
        )}
      </div>
    </section>
  );
}

/** Baked mode: the sounds are in the video, nothing to edit here. */
export function SfxBakedNote() {
  return (
    <p className="font-mono text-xs text-text-dim">
      sfx: the sounds are in the video; re-join with <code>--sfx narration</code> to edit them
    </p>
  );
}
