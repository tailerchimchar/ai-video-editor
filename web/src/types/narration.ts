/*
 * Narration types — hand-mirrored from
 * `api/src/ai_video_editor/narration/models.py` (field names identical)
 * plus the router's `SessionView` (docs/specs/spec-narration.md).
 *
 * Nothing here is game- or kind-specific: a new game or a new
 * narratable thing is a backend change only.
 */

/** What is being narrated: a registered target `kind` and its `key`. */
export interface TargetRef {
  kind: string;
  key: string;
}

/**
 * Where a take starts in the footage, so a re-join can relock it (joined
 * videos with a v3 map). `chapter_id` is the chapter id, or the hook pick id
 * when `hook`; `offset_s` is seconds into that chapter (video time); `rec_s`
 * is the recording second of the anchor point (null for hook anchors).
 */
export interface TakeAnchor {
  chapter_id: string;
  offset_s: number;
  hook: boolean;
  round: string | null;
  rec_s: number | null;
}

/** One recorded take, pinned to the video second it started at. */
export interface Take {
  id: string;
  start_s: number;
  duration_s: number;
  /** File name inside the store's takes folder, e.g. "<id>.webm". */
  media: string;
  has_camera: boolean;
  /** ISO-8601 UTC. */
  created_at: string;
  /** Where in the recorded media this take's audio starts. */
  media_in_s: number;
  /** Alignment nudge, -3..3 s. */
  offset_s: number;
  /** Take gain, (0, 4]. */
  gain: number;
  muted: boolean;
  /** Where `start_s` sits in the footage (joined v3 maps), else null. */
  anchor: TakeAnchor | null;
}

/** A partial edit of a take (all fields optional). */
export interface TakeEdit {
  start_s?: number;
  duration_s?: number;
  media_in_s?: number;
  offset_s?: number;
  gain?: number;
  muted?: boolean;
}

/**
 * The owner's camera box. Position fields are fractions of the video
 * frame (top-left corner); `null` means "use the game profile default".
 */
export interface CameraBox {
  /** Shown in the export; recording the camera is separate. */
  enabled: boolean;
  width_frac: number | null;
  x: number | null;
  y: number | null;
  rounded: boolean;
}

/** How the original audio ducks under the owner's voice. */
export interface AudioMix {
  game_gain: number;
  narration_gain: number;
  duck_threshold: number;
  duck_ratio: number;
  duck_attack_ms: number;
  duck_release_ms: number;
}

/** A span where the game audio is scaled by `level` (silent while `muted`; the level is kept). */
export interface GameAudioRegion {
  id: string;
  start_s: number;
  end_s: number;
  level: number;
  muted: boolean;
}

/**
 * One sound on the SFX lane (narration mode). `at_s` is where the sound's
 * hit lands; `anchor` / `at_game` are the server's pins for a re-join.
 */
export interface SfxCue {
  id: string;
  kind: string;
  at_s: number;
  /** Linear gain, 0..2. */
  volume: number;
  muted: boolean;
  anchor?: TakeAnchor | null;
  at_game?: string | null;
}

/** A library sound the lane can place (`GET /narration/sfx-library`). */
export interface SfxSound {
  kind: string;
  label: string;
  /** `/workspace/...` static url of the file. */
  url: string;
  /** Seconds into the file where the sound should land on its moment. */
  hit_s: number;
  default_volume: number;
}

/** A span where the camera box is overridden. */
export interface CameraRegion {
  id: string;
  start_s: number;
  end_s: number;
  box: CameraBox;
}

/** A labelled point on the timeline. */
export interface Marker {
  at_s: number;
  label: string;
  kind: "chapter" | "game" | "cue" | "insert";
}

/** A sprite sheet of video frames. */
export interface FrameStrip {
  sprite_url: string;
  every_s: number;
  tile_w: number;
  tile_h: number;
  cols: number;
  count: number;
}

/** Waveform peaks for a take or the game audio. */
export interface Peaks {
  rate_hz: number;
  peaks: number[];
}

/** Everything stored for one narrated video. */
export interface NarrationSession {
  target: TargetRef;
  game: string;
  video_fingerprint: string;
  takes: Take[];
  camera: CameraBox;
  mix: AudioMix;
  game_regions: GameAudioRegion[];
  camera_regions: CameraRegion[];
  pinned_intro_s: number | null;
  /** The SFX lane's cues and the render events already seeded (narration mode). */
  sfx?: SfxCue[];
  sfx_seen?: string[];
}

/** A resolved box in output pixels. */
export interface PixelBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

export type ExportStatus = "ok" | "stale" | "no_takes";

/** The frame `SessionView.camera_px` is laid out against. */
export const CAMERA_LAYOUT_FRAME = { w: 1920, h: 1080 } as const;

/** GET /api/v1/narration/{kind}/{key} and most mutations return this. */
export interface SessionView {
  session: NarrationSession;
  /** Browser-loadable URL of the video being narrated (`/workspace/...`). */
  video_url: string;
  game: string;
  /** The video changed since the takes were recorded. */
  stale: boolean;
  /** "baked": the sounds are in the video (SFX row read only); "narration": the session's lane. */
  sfx_mode?: "baked" | "narration";
  /** Cue ids whose footage or piece the current join no longer has. */
  sfx_over_removed?: string[];
  /** Current camera box (owner overrides applied) for a 1920x1080 frame. */
  camera_px: PixelBox;
  /** Game-profile default box for a 1920x1080 frame. */
  default_camera_px?: PixelBox;
  /**
   * The narration folder (`takes/`, `narrated.mp4`) under `/workspace`. Not
   * always next to the video: joined videos keep theirs in `story/_joined/<key>/`.
   */
  narration_url?: string | null;
  /** URL of an existing `narrated.mp4`, or null before the first export. */
  export_url: string | null;
  suggested_shift_s: number | null;
  markers: Marker[];
  /** Ids of takes over footage the re-join removed (drawn red until moved, re-recorded or deleted). */
  over_removed: string[];
}

export interface UploadTakeArgs {
  blob: Blob;
  startS: number;
  durationS: number;
  hasCamera: boolean;
}

/*
 * Hook picks of a joined video — mirrored from
 * `api/src/ai_video_editor/story/hook_edits.py` (`EditPick`, `HookPickView`,
 * `HookView`) and `narration/hook_service.py` (`Storyboard*`). Times are
 * recording seconds; game clock = recording − `offset_s`.
 */

/** One hook clip as saved: a chapter placed at `at_s` on the hook track. */
export interface EditPick {
  id: string;
  chapter_id: string;
  /** Track position, swipes not counted. */
  at_s: number;
  /** > 0 = starts this much earlier than the base window. */
  start_s: number;
  /** > 0 = ends this much later than the base window. */
  end_s: number;
}

/** A kill or death inside a chapter, recording seconds. */
export interface HookEvent {
  rec_s: number;
  kind: string;
}

/** One hook clip with what the page needs to draw and edit it. */
export interface HookPickView extends EditPick {
  round: string;
  chapter_index: number;
  label: string;
  /** Rendered length: window + offsets (+ the freeze in tease mode). */
  len_s: number;
  rec_start_s: number;
  rec_end_s: number;
  base_rec_start_s: number;
  base_rec_end_s: number;
  offset_s: number;
  events: HookEvent[];
  chapter_rec_start_s: number;
  chapter_rec_end_s: number;
  limit_lo_rec_s: number;
  /** null = no upper limit. */
  limit_hi_rec_s: number | null;
  /** Where the rendered piece sits in the mp4; null for a pick not rendered yet. */
  video_start_s: number | null;
  video_end_s: number | null;
  /** The recording window the mp4 shows (the map's base ± its folded offsets); null for a new piece. */
  rendered_rec_start_s: number | null;
  rendered_rec_end_s: number | null;
  /** Differs from what the mp4 shows: the laptop applies it. */
  pending: boolean;
  beyond_chapter_s: number;
}

/** GET /hook — the hook track (the saved edits if any, else the rendered picks). */
export interface HookView {
  mode: string;
  title: string | null;
  rendered_intro_s: number;
  track_end_s: number;
  intro_after_s: number;
  picks: HookPickView[];
  base_digest: string;
  edits_digest: string | null;
  stale_edits: boolean;
  dirty: boolean;
  empty_space_s: number;
  laptop_command: string;
  edits_file: string;
  /** A finished cold open (`story-join --intro`) plays instead of hook clips; absent from an older API. */
  intro?: string | null;
}

/** PUT /hook body. */
export interface HookPicksBody {
  picks: EditPick[];
  mode?: string;
  title?: string | null;
}

export interface StoryboardChapter {
  id: string;
  title: string;
  kind: string;
  game_start_s: number;
  game_end_s: number;
  video_start_s: number;
  kill_times_s: number[];
  death_times_s: number[];
  in_hook: boolean;
  has_hook_window: boolean;
  /** Its base window's rendered length in the hook; null without a window. */
  hook_len_s: number | null;
}

export interface StoryboardGame {
  round: string;
  label: string;
  offset_s: number;
  chapters: StoryboardChapter[];
}

/** GET /storyboard — the whole joined video as data. */
export interface Storyboard {
  schema_version: number;
  video: string;
  title: string;
  rendered_intro_s: number;
  intro_after_s: number;
  outro_s: number;
  hook: HookView;
  games: StoryboardGame[];
  /** The body chapters with their edits (as GET /chapters); absent from an older API. */
  chapters?: ChaptersView;
}

/*
 * Body chapter edits of a joined video — mirrored from
 * `api/src/ai_video_editor/story/hook_edits.py` (`EditChapter`, `HookEdits`)
 * and `story/chapter_edits.py` (`ChapterPiece`, `ChaptersGame`,
 * `ChaptersView`). Recording seconds; game clock = recording − `offset_s`.
 */

/** One chapter (or the right piece of a split one) as saved in the edits file. */
export interface EditChapter {
  id: string;
  /** > 0 = starts this much earlier than the base window; < 0 = trimmed. */
  start_s: number;
  /** > 0 = ends this much later than the base window; < 0 = trimmed. */
  end_s: number;
  /** Removed from the story (never together with offsets). */
  dropped: boolean;
  /** The piece this one was cut from (a split's right piece), else null. */
  split_from: string | null;
  /** A split's right piece: its base start (recording seconds). */
  rec_split_s: number | null;
}

/** The edits file (`WORKSPACE/story/<stem>.edits.json`); v1 had no `chapters`. */
export interface HookEditsFile {
  schema_version: number;
  video: string;
  base_digest: string;
  hook: { mode: string; title: string | null; picks: EditPick[] };
  /** Round → chapter edits (v2). */
  chapters?: Record<string, EditChapter[]>;
}

/** One chapter piece with the edits applied and what the page needs to edit it. */
export interface ChapterPiece {
  id: string;
  round: string;
  /** 0-based in the map's games. */
  game_index: number;
  /** The map chapter it belongs to (its own id when not split off). */
  parent_id: string;
  title: string;
  kind: string;
  base_rec_start_s: number;
  base_rec_end_s: number;
  /** After the offsets (a dropped piece: its cut window). */
  rec_start_s: number;
  rec_end_s: number;
  /** The part of the chapter the splits gave it (where it comes back on restore). */
  cut_rec_start_s: number;
  cut_rec_end_s: number;
  start_s: number;
  end_s: number;
  dropped: boolean;
  split_from: string | null;
  protect_start: boolean;
  protect_end: boolean;
  limit_lo_rec_s: number;
  /** null = no upper limit. */
  limit_hi_rec_s: number | null;
  /** Its rendered place in the mp4; null for a new piece. */
  video_start_s: number | null;
  video_end_s: number | null;
  /** The parent chapter as rendered: its recording window and its mp4 start. */
  rendered_rec_start_s: number;
  rendered_rec_end_s: number;
  rendered_video_start_s: number;
  events: HookEvent[];
  /** Differs from the rendered map. */
  pending: boolean;
  in_hook: boolean;
  /** Recording ranges not in the mp4 ("renders on apply"). */
  gained: [number, number][];
}

export interface ChaptersGame {
  round: string;
  label: string;
  offset_s: number;
  rec_duration_s: number | null;
  pieces: ChapterPiece[];
  /** Footage of the kept pieces (cards not counted). */
  length_s: number;
}

/** GET /chapters — every game's chapter pieces with the edits applied. */
export interface ChaptersView {
  games: ChaptersGame[];
  /** False for a v2 map (then `note` says why). */
  editable: boolean;
  note: string | null;
  dirty: boolean;
  stale_edits: boolean;
  base_digest: string;
  edits_digest: string | null;
  /** Map chapters with a pending piece (a split counts once). */
  change_count: number;
}

/** PUT /chapters body: round → chapter edits (replaces every round). */
export interface ChaptersBody {
  chapters: Record<string, EditChapter[]>;
}

/** An edit `POST /edits/rebase` left out, and why. */
export interface DroppedEdit {
  kind: "hook" | "chapter";
  id: string;
  /** The chapter edit's round (null for a hook pick). */
  round: string | null;
  reason: string;
}

/** POST /edits/rebase — the edits carried over to the current join. */
export interface RebaseResult {
  hook: HookView;
  chapters: ChaptersView;
  /** Hook picks + chapter entries carried over. */
  kept: number;
  dropped: DroppedEdit[];
}
