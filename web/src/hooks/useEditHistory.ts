import { useRef } from "react";
import { createEditHistory, type EditHistory } from "@/lib/editHistory";
import type { TrackClip } from "@/lib/hookTrack";
import type { EditChapter, GameAudioRegion } from "@/types/narration";

/** The `chapters` part of the edits file: round → chapter edits. */
export type ChapterEdits = Record<string, EditChapter[]>;

/** The page's one undo history: hook picks, chapter edits and game-audio regions (D32). */
export type NarrationHistory = EditHistory<TrackClip[], ChapterEdits, GameAudioRegion[]>;

/** One history per page (stable across renders); the hook, chapter and region edits all record into it. */
export function useEditHistory(): NarrationHistory {
  const ref = useRef<NarrationHistory | null>(null);
  if (!ref.current) {
    ref.current = createEditHistory<TrackClip[], ChapterEdits, GameAudioRegion[]>();
  }
  return ref.current;
}
