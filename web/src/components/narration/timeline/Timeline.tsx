import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { usePlayhead } from "@/hooks/usePlayhead";
import { useVideoClock } from "@/hooks/useVideoClock";
import { cn } from "@/lib/cn";
import { bodyTimeOf, markerLaneS } from "@/lib/bodyPreview";
import { fixedIntroOf, layout, trackTimeOf } from "@/lib/hookTrack";
import { sfxCues } from "@/lib/sfxCues";
import { mmss } from "@/lib/time";
import { clampScroll, fit, sToPx, zoomAround, type Viewport } from "@/lib/timeline";
import type {
  AudioMix,
  FrameStrip,
  GameAudioRegion,
  Marker,
  Peaks,
  SfxCue,
  Take,
  TakeEdit,
} from "@/types/narration";
import { ChaptersLane, type ChapterTrackProps } from "./ChaptersLane";
import { FrameStripLane } from "./FrameStripLane";
import { GameAudioLane } from "./GameAudioLane";
import { HookLane, type HookTrackProps } from "./HookLane";
import { HookPreviewLine } from "./HookPreviewLine";
import { LANE_HEIGHT } from "./lane";
import { MarkersLane } from "./MarkersLane";
import { Playhead } from "./Playhead";
import { Ruler } from "./Ruler";
import { SfxLane } from "./SfxLane";
import { TakesLane } from "./TakesLane";

interface TimelineProps {
  /** Video length; nothing is drawn until it is known. */
  durationS: number;
  /** The video the playhead follows (read every frame here, not in the page). */
  video: HTMLVideoElement | null;
  /** While recording: lanes ignore the pointer. */
  disabled?: boolean;
  onSeek: (s: number) => void;

  takes: Take[];
  selectedTakeId: string | null;
  /** Take ids over footage the re-join removed: drawn red. */
  overRemovedTakeIds: ReadonlySet<string>;
  onSelectTake: (takeId: string | null) => void;
  onTakeEdit: (takeId: string, edit: TakeEdit) => void;
  buffers: Map<string, AudioBuffer>;
  waveforms: Map<string, Float32Array>;

  frames: FrameStrip | undefined;
  peaks: Peaks | undefined;
  markers: Marker[];
  regions: GameAudioRegion[];
  selectedRegionId: string | null;
  onSelectRegion: (id: string | null) => void;
  mix: AudioMix;
  onRegionsChange: (regions: GameAudioRegion[]) => void;

  /**
   * The SFX lane in narration mode (`SessionView.sfx_mode`): the session's
   * cues, in mp4 seconds like the takes. Without it the row (editable
   * chapters only) shows where the render put its sounds, read only.
   */
  sfx?: SfxTrackProps;

  /** A joined video with a hook block: the hook lane, and the video after it slides. */
  hook?: HookTrackProps;
  /**
   * The body chapters of a joined video. Editable (v3 map): the CHAPTERS
   * lane replaces the markers lane and the body ripples; read only (v2
   * map): the markers lane stays, with the note.
   */
  chapters?: ChapterTrackProps;
}

export interface SfxTrackProps {
  cues: SfxCue[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  onMove: (id: string, atS: number) => void;
  overRemoved: ReadonlySet<string>;
}

function lanesOf(
  withHook: boolean,
  chapterLane: boolean,
  sfxLane: boolean,
): { label: string; height: number }[] {
  const hookLane = withHook ? [{ label: "hook", height: LANE_HEIGHT.hook }] : [];
  const sfxRow = sfxLane ? [{ label: "sfx", height: LANE_HEIGHT.sfx }] : [];
  // Editable chapters: one video lane (frames under the chapter blocks) and the SFX row.
  const middle = chapterLane
    ? [...hookLane, { label: "video", height: LANE_HEIGHT.chapters }, ...sfxRow]
    : [
        { label: "frames", height: LANE_HEIGHT.frames },
        ...hookLane,
        { label: "markers", height: LANE_HEIGHT.markers },
        ...sfxRow,
      ];
  return [
    { label: "", height: LANE_HEIGHT.ruler },
    ...middle,
    { label: "takes", height: LANE_HEIGHT.takes },
    { label: "game", height: LANE_HEIGHT.game },
  ];
}
const ZOOM_STEP = 1.5;
/** Ctrl+wheel: zoom factor per pixel of wheel delta. */
const WHEEL_ZOOM = 0.0015;
const LINE_PX = 16;
/** While playing, scroll once the playhead passes this share of the width. */
const FOLLOW_AT = 0.9;

/**
 * The narration timeline: ruler, frames, markers, takes and game audio on
 * one zoomable time axis, with the playhead through all of them. Owns the
 * viewport (`null` zoom = fit the whole video); the lanes only draw it.
 * Wheel = pan, ctrl/⌘+wheel = zoom around the cursor.
 *
 * The playhead is read here every frame, so only this component and the
 * playhead re-render while playing: the lanes are memoised and their
 * canvases redraw only when the viewport or their data changes.
 */
export function Timeline(props: TimelineProps) {
  const { chapters } = props;
  // A finished intro (`story-join --intro`) is not a hook track: no hook
  // lane, nothing slides; the video lane shows it as a fixed block.
  const introName = props.hook ? fixedIntroOf(props.hook.hook) : null;
  const hook = introName ? undefined : props.hook;
  const fixedIntro = useMemo(
    () =>
      introName && props.hook
        ? { endS: props.hook.hook.rendered_intro_s, name: introName.split("/").pop()! }
        : null,
    [introName, props.hook],
  );
  // Editable chapters: the body ripples (lib/chapterEdits.ts `bodyLayout`);
  // markers and frames follow their footage, the ruler shows the new length.
  const chapterLane = !!chapters?.rules;
  const bodyLay = chapterLane ? chapters?.lay : undefined;
  const bodySegs = chapterLane ? chapters?.segs : undefined;
  const bodyEdited = !!bodyLay && !!chapters?.chapters.dirty;
  // The hook lane is in track seconds: the video after the rendered intro
  // (frames, markers) slides by `shift` = (track end - n swipes) - rendered
  // intro, 0 for an unchanged hook (lib/hookTrack.ts `layout`).
  const hookClips = hook?.clips;
  const hookView = hook?.hook;
  const hookExtra = hook?.extra;
  const hookLay = useMemo(
    () => (hookClips && hookView ? layout(hookClips, hookView, hookExtra) : null),
    [hookClips, hookView, hookExtra],
  );
  const shiftS = hookLay?.shift ?? 0;
  const introS = hookView?.rendered_intro_s ?? 0;
  // The lane's length: the body as it will render, the hook's shift after the intro.
  const laneEndS =
    props.durationS > 0 ? (bodyEdited ? bodyLay!.totalS : props.durationS) + shiftS : 0;
  // The view also reaches the mp4's end: takes and game audio stay in mp4 seconds.
  const durationS =
    props.durationS > 0 ? Math.max(props.durationS + Math.max(0, shiftS), laneEndS) : 0;
  const sfxLane = chapterLane || !!props.sfx;
  const lanes = lanesOf(!!hook, chapterLane, sfxLane);
  const playheadS = usePlayhead(props.video);
  const { playing } = useVideoClock(props.video);
  const areaRef = useRef<HTMLDivElement>(null);
  const [widthPx, setWidthPx] = useState(0);
  const [zoom, setZoom] = useState<{ pxPerS: number; scrollS: number } | null>(null);

  // Memoised: a new object here would redraw every lane's canvas.
  const view: Viewport | null = useMemo(() => {
    if (widthPx <= 0 || durationS <= 0) return null;
    if (!zoom) return fit(widthPx, durationS);
    const pxPerS = Math.max(zoom.pxPerS, widthPx / durationS);
    return clampScroll({ pxPerS, scrollS: zoom.scrollS, widthPx }, durationS);
  }, [widthPx, durationS, zoom]);
  const viewRef = useRef(view);
  viewRef.current = view;
  const setView = (v: Viewport) => setZoom({ pxPerS: v.pxPerS, scrollS: v.scrollS });
  // The game lane reads the playhead only when a key needs it (a stable
  // getter), so it does not re-render every frame while playing.
  const playheadRef = useRef(playheadS);
  playheadRef.current = playheadS;
  const getPlayheadS = useCallback(() => playheadRef.current, []);

  useEffect(() => {
    const el = areaRef.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidthPx(Math.floor(entry.contentRect.width));
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // Native listener: React's wheel handler is passive and cannot stop the page scrolling.
  useEffect(() => {
    const el = areaRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      const v = viewRef.current;
      if (!v) return;
      e.preventDefault();
      const unit = e.deltaMode === 1 ? LINE_PX : 1;
      if (e.ctrlKey || e.metaKey) {
        const x = e.clientX - el.getBoundingClientRect().left;
        setView(zoomAround(v, Math.exp(-e.deltaY * unit * WHEEL_ZOOM), x, durationS));
      } else {
        const delta = (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) * unit;
        setView(clampScroll({ ...v, scrollS: v.scrollS + delta / v.pxPerS }, durationS));
      }
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [durationS]);

  // Keep the playhead in view while playing (fit mode already shows it all).
  useEffect(() => {
    if (!playing || !view || !zoom) return;
    const x = sToPx(view, playheadS);
    if (x >= 0 && x <= view.widthPx * FOLLOW_AT) return;
    const visibleS = view.widthPx / view.pxPerS;
    const next = clampScroll(
      { ...view, scrollS: playheadS - visibleS * (1 - FOLLOW_AT) },
      durationS,
    );
    // Near the end the scroll is clamped: do not set the same view every frame.
    if (Math.abs(next.scrollS - view.scrollS) > 1e-6) setView(next);
    // Only the playhead moving should scroll; zoom / pan by the user must not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playheadS, playing]);

  /** Zoom by the toolbar, around the playhead when it is in view, else the middle. */
  function zoomBy(factor: number) {
    if (!view) return;
    const x = sToPx(view, playheadS);
    const anchor = x >= 0 && x <= view.widthPx ? x : view.widthPx / 2;
    setView(zoomAround(view, factor, anchor, durationS));
  }

  // With the hook lane, a marker inside the rendered intro is replaced by the
  // lane; the others slide with the video.
  const withHook = !!hook;
  const markers = useMemo(() => {
    const kept = withHook ? props.markers.filter((m) => m.at_s >= introS) : props.markers;
    const out: Marker[] = [];
    for (const m of kept) {
      const at = bodyLay && bodySegs ? markerLaneS(m.at_s, m.kind, bodyLay, bodySegs) : m.at_s;
      if (at !== null) out.push({ ...m, at_s: at + (withHook ? shiftS : 0) });
    }
    return out;
  }, [props.markers, withHook, introS, shiftS, bodyLay, bodySegs]);
  // The CHAPTERS lane draws the chapters itself; the rest stays as a row under them.
  const subMarkers = useMemo(
    () => (chapterLane ? markers.filter((m) => m.kind !== "chapter") : markers),
    [markers, chapterLane],
  );
  const gameMarkers = useMemo(() => markers.filter((m) => m.kind === "game"), [markers]);
  // Ruler, frames and markers seek in body seconds: through the chapter edits when there are any.
  const onSeek = props.onSeek;
  const onSeekBody = chapters?.onSeekBody;
  const seekLane = useMemo(
    () => (chapterLane && onSeekBody ? onSeekBody : onSeek),
    [chapterLane, onSeekBody, onSeek],
  );
  // Frames follow their footage when the body is edited (null = trimmed away).
  const placeFrame = useMemo(
    () =>
      bodyEdited && bodySegs
        ? (v: number) => {
            if (withHook && v < introS) return v + shiftS;
            const b = bodyTimeOf(v, bodySegs);
            return b === null ? null : b + shiftS;
          }
        : undefined,
    [bodyEdited, bodySegs, withHook, introS, shiftS],
  );
  let chapterPlayheadS: number | null = null;
  if (bodySegs && bodyEdited) {
    if (chapters?.holdLaneS != null) chapterPlayheadS = chapters.holdLaneS + shiftS;
    else if (!withHook || playheadS >= introS) {
      const b = bodyTimeOf(playheadS, bodySegs);
      chapterPlayheadS = b === null ? null : b + shiftS;
    }
  }
  const framesH = chapterLane ? 0 : LANE_HEIGHT.frames;
  const chapterLaneTop = LANE_HEIGHT.ruler + (withHook ? LANE_HEIGHT.hook : 0);
  // Baked mode: where the render put its sounds, from the chapter events.
  // Narration mode: the session's cues (mp4 seconds, like the takes).
  const sfxProps = props.sfx;
  const bakedSfx = useMemo(
    () =>
      !sfxProps && chapterLane && chapters
        ? sfxCues(
            chapters.lay,
            shiftS,
            gameMarkers.map((m) => m.at_s),
          ).map((c, i) => ({ id: `baked-${i}`, kind: c.kind, at_s: c.at_s, volume: 1, muted: false }))
        : [],
    [sfxProps, chapterLane, chapters, shiftS, gameMarkers],
  );
  const seekSfx = useMemo(
    () => (sfxProps ? onSeek : (s: number) => seekLane(Math.max(0, s - shiftS))),
    [sfxProps, onSeek, seekLane, shiftS],
  );
  const noSelect = useCallback(() => {}, []);
  const hookPlayheadS = hookView && hookLay ? trackTimeOf(playheadS, hookLay, hookView) : null;

  return (
    <section className="surface-elevated space-y-3 rounded-lg p-4">
      <header className="flex items-center gap-3 font-mono text-xs text-text-muted">
        <span>takes · {props.takes.length}</span>
        <span className="text-text-dim">
          {mmss(playheadS)} / {mmss(props.durationS)}
          {bodyEdited && laneEndS > 0 && Math.abs(laneEndS - props.durationS) > 0.05
            ? ` → ${mmss(laneEndS)} after apply`
            : ""}
        </span>
        {chapters && !chapters.rules && chapters.chapters.note && (
          <span className="text-text-dim">chapters: {chapters.chapters.note}</span>
        )}
        <span className="ml-auto hidden text-text-dim md:inline">
          wheel = pan · ctrl+wheel = zoom
        </span>
        <div className="flex gap-1">
          <Button
            size="sm"
            aria-label="zoom out"
            disabled={!view}
            onClick={() => zoomBy(1 / ZOOM_STEP)}
          >
            −
          </Button>
          <Button size="sm" aria-label="zoom in" disabled={!view} onClick={() => zoomBy(ZOOM_STEP)}>
            +
          </Button>
          <Button size="sm" disabled={!zoom} onClick={() => setZoom(null)}>
            fit
          </Button>
        </div>
      </header>
      {hookView && hookLay && (
        <HookPreviewLine
          lay={hookLay}
          hook={hookView}
          extra={hookExtra ?? []}
          videoS={props.durationS}
          playheadS={playheadS}
          trackS={hookPlayheadS}
        />
      )}

      <div className="flex">
        <div className="w-16 shrink-0 font-mono text-[10px] uppercase tracking-wider text-text-dim">
          {lanes.map((lane, i) => (
            <div key={i} className="flex items-center" style={{ height: lane.height }}>
              {lane.label}
            </div>
          ))}
        </div>

        <div
          ref={areaRef}
          className={cn(
            "relative min-w-0 flex-1 select-none overflow-hidden rounded bg-bg-overlay",
            props.disabled && "pointer-events-none opacity-70",
          )}
        >
          {view ? (
            <>
              <Ruler
                view={view}
                durationS={bodyEdited ? laneEndS : durationS}
                shiftS={shiftS}
                onSeek={seekLane}
              />
              {!chapterLane && (
                <FrameStripLane
                  view={view}
                  frames={props.frames}
                  shiftS={shiftS}
                  placeS={placeFrame}
                  onSeek={seekLane}
                />
              )}
              {hook && (
                <HookLane
                  {...hook}
                  view={view}
                  video={props.video}
                  disabled={!!props.disabled}
                  onSeek={props.onSeek}
                />
              )}
              {chapters && chapterLane ? (
                <ChaptersLane
                  {...chapters}
                  viewport={view}
                  offsetS={shiftS}
                  subMarkers={subMarkers}
                  disabled={!!props.disabled}
                  intro={fixedIntro}
                  frames={
                    <FrameStripLane
                      view={view}
                      frames={props.frames}
                      shiftS={shiftS}
                      placeS={placeFrame}
                      height={LANE_HEIGHT.chapters - 22}
                    />
                  }
                />
              ) : (
                <MarkersLane view={view} markers={markers} shiftS={shiftS} onSeek={seekLane} />
              )}
              {sfxLane && (
                <SfxLane
                  view={view}
                  cues={sfxProps ? sfxProps.cues : bakedSfx}
                  editable={!!sfxProps}
                  selectedId={sfxProps?.selectedId ?? null}
                  onSelect={sfxProps?.onSelect ?? noSelect}
                  onMove={sfxProps?.onMove ?? noSelect}
                  overRemoved={sfxProps?.overRemoved}
                  onSeek={seekSfx}
                  disabled={!!props.disabled}
                />
              )}
              <TakesLane
                view={view}
                takes={props.takes}
                selectedId={props.selectedTakeId}
                overRemoved={props.overRemovedTakeIds}
                buffers={props.buffers}
                waveforms={props.waveforms}
                onSelect={props.onSelectTake}
                onEdit={props.onTakeEdit}
                onSeek={props.onSeek}
              />
              <GameAudioLane
                view={view}
                durationS={durationS}
                peaks={props.peaks}
                regions={props.regions}
                takes={props.takes}
                mix={props.mix}
                onRegionsChange={props.onRegionsChange}
                onSeek={props.onSeek}
                getPlayheadS={getPlayheadS}
                disabled={!!props.disabled}
                selectedId={props.selectedRegionId}
                onSelect={props.onSelectRegion}
              />
              {gameMarkers.map((m, i) => {
                const x = sToPx(view, m.at_s);
                if (x < 0 || x > view.widthPx) return null;
                // where each game starts, through every lane, tagged at the bottom
                return (
                  <div
                    key={`${m.at_s}-${m.label}`}
                    title={`game ${i + 1} starts: ${m.label}`}
                    className="pointer-events-none absolute bottom-0"
                    style={{ left: x, top: LANE_HEIGHT.ruler }}
                  >
                    <div className="absolute bottom-0 top-0 w-px bg-accent opacity-40" />
                    <span className="absolute bottom-0 left-1 whitespace-nowrap rounded-sm bg-accent px-1 font-mono text-[9px] leading-[14px] text-bg-base">
                      game {i + 1}
                    </span>
                  </div>
                );
              })}
              {hookPlayheadS !== null && Math.abs(hookPlayheadS - playheadS) > 0.05 && (
                <div
                  className="pointer-events-none absolute z-20 w-px bg-text-primary opacity-60"
                  title="the playhead on the hook track"
                  style={{
                    left: sToPx(view, hookPlayheadS),
                    top: LANE_HEIGHT.ruler + framesH,
                    height: LANE_HEIGHT.hook,
                  }}
                />
              )}
              {chapterPlayheadS !== null && Math.abs(chapterPlayheadS - playheadS) > 0.05 && (
                <div
                  className="pointer-events-none absolute z-20 w-px bg-text-primary opacity-60"
                  title="the playhead on the chapters as they will render"
                  style={{
                    left: sToPx(view, chapterPlayheadS),
                    top: chapterLaneTop,
                    height: LANE_HEIGHT.chapters,
                  }}
                />
              )}
              <Playhead view={view} atS={playheadS} />
            </>
          ) : (
            <p
              className="flex items-center px-3 font-mono text-xs text-text-dim"
              style={{ height: lanes.reduce((h, l) => h + l.height, 0) }}
            >
              loading video…
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
