import { useEffect, useRef, type MutableRefObject } from "react";
import { blocksBrowser, editKeyOf } from "@/lib/editKeys";
import { clipOf, pasteCue, removeCue, type SfxClip } from "@/lib/sfxEdits";
import type { SfxCue } from "@/types/narration";

interface Options {
  /** Narration mode only. */
  enabled: boolean;
  recording: boolean;
  selectedId: string | null;
  cues: SfxCue[];
  /** The page's clipboard: what Ctrl+C kept. */
  clipboard: MutableRefObject<SfxClip | null>;
  getPlayheadS: () => number;
  durationS: number;
  onChange: (cues: SfxCue[]) => void;
  onSelect: (id: string | null) => void;
}

/**
 * The SFX lane's keys: Delete removes the selected cue, Escape deselects,
 * Ctrl+C copies its kind and volume, Ctrl+V pastes a cue at the playhead
 * (with or without a selection) and selects it. Never while typing or
 * recording; undo is the page's.
 */
export function useSfxKeys(opts: Options) {
  const live = useRef(opts);
  live.current = opts;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const o = live.current;
      if (!o.enabled) return;
      const action = editKeyOf(e, o.recording);
      if (!action) return;
      if (blocksBrowser(e)) e.preventDefault();
      const selected = o.selectedId ? o.cues.find((c) => c.id === o.selectedId) : undefined;
      if (action === "paste") {
        if (!o.clipboard.current) return;
        e.preventDefault();
        const next = pasteCue(o.cues, o.clipboard.current, o.getPlayheadS(), o.durationS);
        const added = next.find((c) => !o.cues.some((p) => p.id === c.id));
        o.onChange(next);
        o.onSelect(added?.id ?? null);
        return;
      }
      if (!selected) return;
      if (action === "copy") {
        e.preventDefault();
        o.clipboard.current = clipOf(selected);
      } else if (action === "delete") {
        e.preventDefault();
        o.onChange(removeCue(o.cues, selected.id));
        o.onSelect(null);
      } else if (action === "escape") {
        o.onSelect(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}
