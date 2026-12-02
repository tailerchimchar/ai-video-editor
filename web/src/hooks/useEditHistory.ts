import { useRef } from "react";
import { createEditHistory, type EditHistory } from "@/lib/editHistory";
import type { TrackClip } from "@/lib/hookTrack";
import type { EditChapter, GameAudioRegion, SfxCue } from "@/types/narration";

/** The `chapters` part of the edits file: round → chapter edits. */
export type ChapterEdits = Record<string, EditChapter[]>;

/** The page's one undo history: hook picks, chapter edits, game-audio regions and sfx cues (D32). */
export type NarrationHistory = EditHistory<TrackClip[], ChapterEdits, GameAudioRegion[], SfxCue[]>;

/** One history per page (stable across renders); every lane's edits record into it. */
export function useEditHistory(): NarrationHistory {
  const ref = useRef<NarrationHistory | null>(null);
  if (!ref.current) {
    ref.current = createEditHistory<TrackClip[], ChapterEdits, GameAudioRegion[], SfxCue[]>();
  }
  return ref.current;
}
