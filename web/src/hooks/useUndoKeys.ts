import { useEffect, useRef } from "react";
import { editKeyOf } from "@/lib/editKeys";

/**
 * Ctrl+Z undo, Ctrl+Shift+Z / Ctrl+Y redo for the whole page (one history
 * for the hook and the chapters, D32), never while typing or recording.
 * `enabled` false = no listener effect (a video without edits).
 */
export function useUndoKeys(opts: {
  enabled: boolean;
  recording: boolean;
  undo: () => void;
  redo: () => void;
}) {
  const live = useRef(opts);
  live.current = opts;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const o = live.current;
      if (!o.enabled) return;
      const action = editKeyOf(e, o.recording);
      if (action === "undo") {
        e.preventDefault();
        o.undo();
      } else if (action === "redo") {
        e.preventDefault();
        o.redo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}
