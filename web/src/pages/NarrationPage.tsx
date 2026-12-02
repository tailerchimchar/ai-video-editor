import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { narratedVideoUrl } from "@/api/narration";
import { CameraBoxEditor } from "@/components/narration/CameraBoxEditor";
import { CameraSettings } from "@/components/narration/CameraSettings";
import { ExportPanel } from "@/components/narration/ExportPanel";
import { HookChangesBadge } from "@/components/narration/HookChangesBadge";
import { HookInspector } from "@/components/narration/HookInspector";
import { MixPanel } from "@/components/narration/MixPanel";
import { RecordControls } from "@/components/narration/RecordControls";
import { StoryboardPanel } from "@/components/narration/StoryboardPanel";
import { SuggestionsPanel } from "@/components/narration/SuggestionsPanel";
import { RegionInspector } from "@/components/narration/RegionInspector";
import { SfxAddRow, SfxBakedNote, SfxInspector } from "@/components/narration/SfxInspector";
import { TakeInspector } from "@/components/narration/TakeInspector";
import { Timeline } from "@/components/narration/timeline/Timeline";
import { VideoPlayer } from "@/components/VideoPlayer";
import { VideoSwitcher } from "@/components/VideoSwitcher";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { PageShell } from "@/components/ui/PageShell";
import { useAudioContext } from "@/hooks/useAudioContext";
import { useAudioLevel } from "@/hooks/useAudioLevel";
import { useBodyPreview } from "@/hooks/useBodyPreview";
import { useChapterEdits } from "@/hooks/useChapterEdits";
import { useEditHistory } from "@/hooks/useEditHistory";
import { droppedLabel, rebaseSummary, useEditsRebase } from "@/hooks/useEditsRebase";
import { useFrameStrip } from "@/hooks/useFrameStrip";
import { useHookPicks } from "@/hooks/useHookPicks";
import { useJob } from "@/hooks/useJob";
import { useMediaDevices } from "@/hooks/useMediaDevices";
import { useMediaStream } from "@/hooks/useMediaStream";
import { useMixPreview } from "@/hooks/useMixPreview";
import { useNarrationSession } from "@/hooks/useNarrationSession";
import { useSfxBuffers } from "@/hooks/useSfxBuffers";
import { useSfxKeys } from "@/hooks/useSfxKeys";
import { useSfxLibrary } from "@/hooks/useSfxLibrary";
import { addCue, moveCue, patchCue, removeCue, type SfxClip } from "@/lib/sfxEdits";
import { usePeaks } from "@/hooks/usePeaks";
import { useStoryboard } from "@/hooks/useStoryboard";
import { useTakeBuffers } from "@/hooks/useTakeBuffers";
import { useTakeCapture } from "@/hooks/useTakeCapture";
import { useUndoKeys } from "@/hooks/useUndoKeys";
import { useVideoDuration } from "@/hooks/useVideoDuration";
import { bodySegments } from "@/lib/bodyPreview";
import { bodyLayout, NOTE_RENDERS_ON_APPLY } from "@/lib/chapterEdits";
import { travel } from "@/lib/editHistory";
import { layout, toClips, type TrackClip } from "@/lib/hookTrack";
import { clampRegions } from "@/lib/regions";
import { effectiveStart, overRemovedIds } from "@/lib/takeEdits";
import type {
  GameAudioRegion,
  RebaseResult,
  SessionView,
  SfxCue,
  TargetRef,
} from "@/types/narration";

/**
 * `/narrate/:kind/:key` — record voice (and optionally camera) takes over
 * a finished video, edit them on the timeline (trim, nudge, split, mute,
 * gain), shape the game audio (regions, mix), place the camera box, export
 * `narrated.mp4`.
 *
 * Nothing here knows about a game or a kind: the target comes from the
 * route, the video URL and camera layout from the API.
 */
/** Why a take cannot be recorded over footage an extend adds (D39). */
const RECORD_HOLD_NOTE = `${NOTE_RENDERS_ON_APPLY}: no recording over footage the video does not have yet`;

export function NarrationPage() {
  const { kind, key } = useParams<{ kind: string; key: string }>();
  if (!kind || !key) return null;
  // Keyed so switching targets resets every piece of local state.
  return <NarrationWorkspace key={`${kind}/${key}`} target={{ kind, key }} />;
}

function NarrationWorkspace({ target }: { target: TargetRef }) {
  const narration = useNarrationSession(target);
  const view = narration.session.data;
  const overRemovedList = view?.over_removed;
  const overRemoved = useMemo(
    () => overRemovedIds({ over_removed: overRemovedList ?? [] }),
    [overRemovedList],
  );

  // Media input
  const [cameraOn, setCameraOn] = useState(false);
  const [microphoneId, setMicrophoneId] = useState("");
  const [cameraId, setCameraId] = useState("");
  // The mic/camera are held only while checking the mic or recording a take,
  // never just because the page is open.
  const [checkingMic, setCheckingMic] = useState(false);
  const [armed, setArmed] = useState(false); // Record pressed, until the take ends
  const media = useMediaStream({
    enabled: checkingMic || armed,
    camera: cameraOn,
    microphoneId,
    cameraId,
  });
  const devices = useMediaDevices(media.stream);
  const level = useAudioLevel(media.stream);

  // Video + takes
  const [video, setVideo] = useState<HTMLVideoElement | null>(null);
  // Only the length: the playhead is read inside the timeline and the take
  // panel, so this page does not re-render while the video plays.
  const durationS = useVideoDuration(video);
  const capture = useTakeCapture({
    video,
    stream: media.stream,
    onTake: (take) => narration.addTake.mutate(take),
  });

  // Timeline data: frames + game peaks from the API, take waveforms decoded here.
  const frames = useFrameStrip(target);
  const peaks = usePeaks(target);
  const audio = useAudioContext();
  const { buffers, waveforms } = useTakeBuffers(view, audio.ctx);
  // The SFX lane (narration mode: the join left the sounds to this page).
  const sfxMode = view?.sfx_mode ?? "baked";
  const narrationSfx = sfxMode === "narration";
  const sfxLibrary = useSfxLibrary(narrationSfx);
  const sfxBuffers = useSfxBuffers(sfxLibrary.data, audio.ctx);
  const sessionSfx = view?.session.sfx;
  const cues = useMemo(() => sessionSfx ?? [], [sessionSfx]);
  const sfxOverRemovedList = view?.sfx_over_removed;
  const sfxOverRemoved = useMemo(
    () => new Set(sfxOverRemovedList ?? []),
    [sfxOverRemovedList],
  );
  // The full mix (game audio + every take and sfx cue, ducked) plays through Web Audio.
  const { playSound } = useMixPreview({
    video,
    session: view?.session,
    buffers,
    enabled: !capture.recording,
    audio,
    sfx: narrationSfx ? cues : undefined,
    sfxBuffers,
    library: sfxLibrary.data,
  });
  const [selectedTakeId, setSelectedTakeId] = useState<string | null>(null);
  const [selectedRegionId, setSelectedRegionId] = useState<string | null>(null);
  const [selectedSfxId, setSelectedSfxId] = useState<string | null>(null);
  const sfxClipboard = useRef<SfxClip | null>(null);

  // The hook track and the body chapters (joined videos whose map has a hook
  // block), with one undo history for both (D32); one selection on the
  // timeline: a take, a hook clip or a chapter.
  const history = useEditHistory();
  const hookPicks = useHookPicks(target, history);
  const hookView = hookPicks.view;
  const chapterEdits = useChapterEdits(target, history, hookView);
  const chaptersView = chapterEdits.view;
  const storyboard = useStoryboard(target, !!hookView);
  const [selectedHookId, setSelectedHookId] = useState<string | null>(null);
  const [selectedChapterId, setSelectedChapterId] = useState<string | null>(null);
  const [hookNote, setHookNote] = useState<string | null>(null);
  const editsRebase = useEditsRebase(target);
  const [rebased, setRebased] = useState<RebaseResult | null>(null);
  // The body as it will render (ripple) and how the player walks it.
  const bodyLay = useMemo(
    () => (chaptersView && durationS > 0 ? bodyLayout(chaptersView, durationS) : null),
    [chaptersView, durationS],
  );
  const bodySegs = useMemo(() => (bodyLay ? bodySegments(bodyLay) : []), [bodyLay]);
  const preview = useBodyPreview({
    video,
    segs: bodySegs,
    active: chapterEdits.editable && !!chaptersView?.dirty,
    recording: capture.recording,
    onHoldStoppedTake: () => setHookNote(RECORD_HOLD_NOTE),
  });
  const hookClips = useMemo(() => (hookView ? toClips(hookView) : []), [hookView]);
  const hookLay = useMemo(
    () => (hookView ? layout(hookClips, hookView, hookPicks.extra) : null),
    [hookClips, hookView, hookPicks.extra],
  );
  // One selection on the whole timeline: a take, a hook clip, a chapter, a region or a cue.
  const clearOthers = (keep: "take" | "hook" | "chapter" | "region" | "sfx") => {
    if (keep !== "take") setSelectedTakeId(null);
    if (keep !== "hook") setSelectedHookId(null);
    if (keep !== "chapter") setSelectedChapterId(null);
    if (keep !== "region") setSelectedRegionId(null);
    if (keep !== "sfx") setSelectedSfxId(null);
  };
  const selectTake = (takeId: string | null) => {
    setSelectedTakeId(takeId);
    if (takeId) clearOthers("take");
  };
  const selectHook = (pickId: string | null) => {
    setSelectedHookId(pickId);
    if (pickId) clearOthers("hook");
  };
  const selectChapter = (pieceId: string | null) => {
    setSelectedChapterId(pieceId);
    if (pieceId) clearOthers("chapter");
  };
  const selectRegion = (regionId: string | null) => {
    setSelectedRegionId(regionId);
    if (regionId) clearOthers("region");
  };
  const selectSfx = (cueId: string | null) => {
    setSelectedSfxId(cueId);
    if (cueId) clearOthers("sfx");
  };
  const changeHook = (clips: TrackClip[]) => void hookPicks.setPicks(clips);
  const travelHistory = (dir: "undo" | "redo") =>
    travel(history, dir, {
      picks: hookPicks.saveStep,
      chapters: chapterEdits.saveStep,
      regions: (value, back) => narration.saveGameRegions.mutate(value, { onError: back }),
      sfx: (value, back) => narration.saveSfx.mutate(value, { onError: back }),
    });
  useUndoKeys({
    enabled: true,
    recording: capture.recording,
    undo: () => travelHistory("undo"),
    redo: () => travelHistory("redo"),
  });
  /** Discard every saved change (DELETE /hook, then DELETE /chapters): one undo step. */
  async function discardAll() {
    try {
      const picks = await hookPicks.discardPicks();
      const chapters = chapterEdits.view ? await chapterEdits.discardChapters() : {};
      history.recordBoth({ picks, chapters });
      setHookNote(null);
      setRebased(null);
    } catch {
      // the error line shows it (the hooks' mutation errors)
    }
  }
  /**
   * Rebase on 409 (spec §4.9): keep the edits whose chapters still resolve
   * in the current join, list the rest; one undo step.
   */
  async function rebaseAll() {
    try {
      const res = await editsRebase.rebase();
      const picks = hookPicks.adoptView(res.hook);
      const chapters = chapterEdits.adoptView(res.chapters);
      history.recordBoth({ picks, chapters });
      setHookNote(null);
      setRebased(res);
    } catch {
      // the error line shows it (editsRebase.error)
    }
  }
  // Regions never reach past the video's end (a shift-relock or a shorter
  // re-render can leave them there): drawn clamped, saved clamped.
  const gameRegions = view?.session.game_regions;
  const regions = useMemo(
    () => clampRegions(gameRegions ?? [], durationS),
    [gameRegions, durationS],
  );
  // Regions are a part of the page's one undo history: seeded as loaded,
  // one step per change (drawn, resized, re-levelled, split, deleted).
  const regionsSeeded = useRef(false);
  useEffect(() => {
    if (gameRegions && !regionsSeeded.current) {
      regionsSeeded.current = true;
      history.seed("regions", gameRegions);
    }
  }, [gameRegions, history]);
  const changeRegions = (next: GameAudioRegion[]) => {
    const clamped = clampRegions(next, durationS);
    history.record("regions", clamped);
    narration.saveGameRegions.mutate(clamped);
  };
  /** A relock moved every region and cue on the server: the history's current step takes the new lists. */
  const recordRelocked = (v: SessionView) => {
    history.recordBoth({ regions: v.session.game_regions, sfx: v.session.sfx ?? [] });
  };
  const seek = (s: number) => {
    if (video) video.currentTime = s;
  };
  // The SFX cues are a part of the same history: seeded as loaded, one step per change.
  const sfxSeeded = useRef(false);
  useEffect(() => {
    if (sessionSfx && narrationSfx && !sfxSeeded.current) {
      sfxSeeded.current = true;
      history.seed("sfx", sessionSfx);
    }
  }, [sessionSfx, narrationSfx, history]);
  const changeSfx = (next: SfxCue[]) => {
    history.record("sfx", next);
    narration.saveSfx.mutate(next);
  };
  const getPlayheadS = () => video?.currentTime ?? 0;
  useSfxKeys({
    enabled: narrationSfx,
    recording: capture.recording,
    selectedId: selectedSfxId,
    cues,
    clipboard: sfxClipboard,
    getPlayheadS,
    durationS,
    onChange: changeSfx,
    onSelect: selectSfx,
  });

  // Record = arm the devices, start the take once the stream is live; the
  // devices are released when the take ends (or permission is refused).
  const startedRef = useRef(false);
  const startCapture = capture.start;
  useEffect(() => {
    if (!armed) {
      startedRef.current = false;
      return;
    }
    if (media.error) {
      setArmed(false);
      return;
    }
    if (media.stream && !startedRef.current) {
      startedRef.current = true;
      startCapture();
    }
  }, [armed, media.stream, media.error, startCapture]);
  useEffect(() => {
    if (startedRef.current && !capture.recording) setArmed(false);
  }, [capture.recording]);

  // Export
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob(jobId);

  const cameraPreview = useMemo(
    () =>
      cameraOn && media.stream && media.stream.getVideoTracks().length > 0 ? media.stream : null,
    [cameraOn, media.stream],
  );

  const backLink = (
    <>
      <VideoSwitcher kind={target.kind} videoKey={target.key} />
      <Link to="/">
        <Button variant="ghost" size="sm">
          ← home
        </Button>
      </Link>
    </>
  );

  if (narration.session.isError) {
    return (
      <PageShell>
        <PageHeader
          title="Narrate"
          subtitle={`${target.kind} · ${target.key}`}
          trailing={backLink}
        />
        <p className="font-mono text-sm text-danger">
          could not load this video · {(narration.session.error as Error).message}
        </p>
      </PageShell>
    );
  }

  if (!view) {
    return (
      <PageShell>
        <PageHeader
          title="Narrate"
          subtitle={`${target.kind} · ${target.key}`}
          trailing={backLink}
        />
        <p className="font-mono text-sm text-text-muted">loading…</p>
      </PageShell>
    );
  }

  const { session } = view;
  const busy = capture.recording;
  const failed: { error: unknown }[] = [
    narration.editTake,
    narration.splitTake,
    narration.saveMix,
    narration.saveGameRegions,
    narration.saveSfx,
    narration.resetSfx,
    narration.removeTake,
  ];
  const failure = failed.find((m) => m.error)?.error;
  const editError = failure ? (failure as Error).message : null;
  const selectedTake = session.takes.find((t) => t.id === selectedTakeId);
  const selectedRegion = regions.find((g) => g.id === selectedRegionId);
  const selectedSfx = narrationSfx ? cues.find((c) => c.id === selectedSfxId) : undefined;
  const sfxSounds = sfxLibrary.data ?? [];
  const selectedHook = hookLay?.hooks.find((h) => h.clip.id === selectedHookId);

  return (
    <PageShell>
      <PageHeader
        title="Narrate"
        subtitle={`${target.kind} · ${target.key}`}
        trailing={
          <>
            <Badge tone="muted">{view.game}</Badge>
            {view.stale && <Badge tone="danger">stale</Badge>}
            {hookView && (
              <HookChangesBadge
                hook={hookView}
                clips={hookClips}
                rendered={hookPicks.rendered}
                storyboard={storyboard.data}
                chapters={chaptersView}
                stem={target.key}
                takes={session.takes}
                onChange={changeHook}
                onDiscard={() => void discardAll()}
              />
            )}
            {backLink}
          </>
        }
      />

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-12">
        <div className="space-y-6 lg:col-span-8">
          <div className="relative">
            <VideoPlayer ref={setVideo} src={view.video_url} />
            <CameraBoxEditor
              cameraPx={view.camera_px}
              camera={session.camera}
              preview={cameraPreview}
              onSave={(camera) => narration.saveCamera.mutate(camera)}
            />
          </div>

          <Timeline
            durationS={durationS}
            video={video}
            disabled={busy}
            onSeek={seek}
            takes={session.takes}
            selectedTakeId={selectedTakeId}
            overRemovedTakeIds={overRemoved}
            onSelectTake={selectTake}
            onTakeEdit={(takeId, edit) => narration.editTake.mutate({ takeId, edit })}
            buffers={buffers}
            waveforms={waveforms}
            frames={frames.data}
            peaks={peaks.data}
            markers={view.markers}
            regions={regions}
            mix={session.mix}
            selectedRegionId={selectedRegionId}
            onSelectRegion={selectRegion}
            onRegionsChange={changeRegions}
            sfx={
              narrationSfx
                ? {
                    cues,
                    selectedId: selectedSfxId,
                    onSelect: selectSfx,
                    onMove: (id, atS) => changeSfx(moveCue(cues, id, atS, durationS)),
                    overRemoved: sfxOverRemoved,
                  }
                : undefined
            }
            hook={
              hookView && {
                hook: hookView,
                clips: hookClips,
                extra: hookPicks.extra,
                storyboard: storyboard.data,
                selectedId: selectedHookId,
                onSelect: selectHook,
                onChange: changeHook,
                onNote: setHookNote,
              }
            }
            chapters={
              chaptersView && bodyLay
                ? {
                    chapters: chaptersView,
                    lay: bodyLay,
                    segs: bodySegs,
                    rules: chapterEdits.rules,
                    videoS: durationS,
                    selectedId: selectedChapterId,
                    onSelect: selectChapter,
                    onTrim: chapterEdits.trim,
                    onDrop: chapterEdits.drop,
                    onSplit: chapterEdits.split,
                    onNote: setHookNote,
                    onSeekBody: preview.seekBody,
                    playheadBodyS: preview.playheadBodyS,
                    holdLaneS: preview.holdLaneS,
                  }
                : undefined
            }
          />
          {editError && <p className="font-mono text-xs text-danger">{editError}</p>}
          {(hookPicks.error || chapterEdits.error || hookNote || editsRebase.error) && (
            <p className="flex items-center gap-2 font-mono text-xs text-danger">
              {editsRebase.error ?? hookPicks.error ?? chapterEdits.error ?? hookNote}
              {(hookPicks.stale || chapterEdits.stale) && (
                <Button
                  size="sm"
                  disabled={editsRebase.rebasing}
                  title="keep the changes whose chapters are still in the video, list the rest"
                  onClick={() => void rebaseAll()}
                >
                  rebase
                </Button>
              )}
              {(hookPicks.stale ||
                hookPicks.broken ||
                chapterEdits.stale ||
                chapterEdits.broken) && (
                <Button size="sm" variant="danger" onClick={() => void discardAll()}>
                  discard
                </Button>
              )}
            </p>
          )}
          {rebased && <RebaseNote result={rebased} onClose={() => setRebased(null)} />}
        </div>

        <aside className="space-y-6 lg:col-span-4">
          <RecordControls
            recording={capture.recording}
            starting={armed && !capture.recording}
            canRecord={!!video && !armed}
            onRecord={() => {
              if (preview.holding) {
                setHookNote(RECORD_HOLD_NOTE);
                return;
              }
              audio.ensure();
              setArmed(true);
            }}
            checkingMic={checkingMic}
            onCheckMic={setCheckingMic}
            onStop={capture.stop}
            cameraOn={cameraOn}
            onCameraToggle={setCameraOn}
            microphones={devices.microphones}
            cameras={devices.cameras}
            microphoneId={microphoneId}
            cameraId={cameraId}
            onMicrophoneChange={setMicrophoneId}
            onCameraChange={setCameraId}
            level={level}
            streamError={media.error}
            uploading={narration.addTake.isPending}
            uploadError={narration.addTake.error?.message ?? null}
          />

          {hookView && selectedHook && (
            <HookInspector
              key={`${selectedHook.clip.id}:${selectedHook.clip.start_s}:${selectedHook.clip.end_s}`}
              span={selectedHook}
              total={hookLay?.hooks.length ?? 0}
              hook={hookView}
              clips={hookClips}
              extra={hookPicks.extra}
              storyboard={storyboard.data}
              videoKey={target.key}
              onChange={changeHook}
              onClose={() => selectHook(null)}
            />
          )}
          {hookView && !selectedHook && !selectedTake && !selectedRegion && !selectedSfx && (
            <StoryboardPanel
              storyboard={storyboard.data}
              hook={hookView}
              clips={hookClips}
              extra={hookPicks.extra}
              onApply={hookPicks.setPicks}
              chapters={chaptersView}
              onApplyChapters={chapterEdits.editable ? chapterEdits.apply : undefined}
              onRestore={chapterEdits.editable ? chapterEdits.restore : undefined}
            />
          )}

          {selectedRegion && (
            <RegionInspector
              key={selectedRegion.id}
              region={selectedRegion}
              regions={regions}
              video={video}
              onChange={changeRegions}
              onDeselect={() => setSelectedRegionId(null)}
            />
          )}

          {selectedTake && (
            <TakeInspector
              key={selectedTake.id}
              take={selectedTake}
              overRemoved={overRemoved.has(selectedTake.id)}
              video={video}
              busy={busy || narration.splitTake.isPending || narration.removeTake.isPending}
              onEdit={(edit) => narration.editTake.mutate({ takeId: selectedTake.id, edit })}
              onPlay={() => {
                audio.ensure();
                if (!video) return;
                video.currentTime = effectiveStart(selectedTake);
                void video.play();
              }}
              onSplit={(atS) => narration.splitTake.mutate({ takeId: selectedTake.id, atS })}
              onDelete={() => narration.removeTake.mutate(selectedTake.id)}
              onDeselect={() => setSelectedTakeId(null)}
            />
          )}

          {narrationSfx && (
            <SfxAddRow
              library={sfxLibrary.data}
              onAdd={(sound) =>
                changeSfx(addCue(cues, sound.kind, getPlayheadS(), sound.default_volume, durationS))
              }
              onReset={() =>
                narration.resetSfx.mutate(undefined, {
                  onSuccess: (v) => history.record("sfx", v.session.sfx ?? []),
                })
              }
            />
          )}
          {selectedSfx && (
            <SfxInspector
              key={selectedSfx.id}
              cue={selectedSfx}
              sound={sfxSounds.find((s) => s.kind === selectedSfx.kind)}
              overRemoved={sfxOverRemoved.has(selectedSfx.id)}
              onEdit={(patch) => changeSfx(patchCue(cues, selectedSfx.id, patch))}
              onPlay={() => playSound(selectedSfx.kind, selectedSfx.volume)}
              onDelete={() => {
                changeSfx(removeCue(cues, selectedSfx.id));
                setSelectedSfxId(null);
              }}
            />
          )}
          {!narrationSfx && chapterEdits.editable && <SfxBakedNote />}

          <MixPanel mix={session.mix} onSave={(mix) => narration.saveMix.mutate(mix)} />

          <section className="surface-elevated space-y-3 rounded-lg p-4">
            <h2 className="font-mono text-xs uppercase tracking-wider text-text-muted">
              camera box
            </h2>
            <p className="font-mono text-xs text-text-dim">
              Drag the box on the video to move it; drag its corner to resize.
            </p>
            <CameraSettings
              camera={session.camera}
              busy={narration.saveCamera.isPending}
              onSave={(camera) => narration.saveCamera.mutate(camera)}
            />
          </section>

          <SuggestionsPanel target={target} onSeek={seek} />

          <ExportPanel
            stale={view.stale}
            takeCount={session.takes.filter((t) => !t.muted).length}
            onRelock={() => narration.relockTakes.mutate(0, { onSuccess: recordRelocked })}
            suggestedShiftS={view.suggested_shift_s}
            onShiftRelock={(s) => narration.relockTakes.mutate(s, { onSuccess: recordRelocked })}
            onDeleteAllTakes={() => narration.removeAllTakes.mutate(session.takes.map((t) => t.id))}
            resolvingStale={narration.relockTakes.isPending || narration.removeAllTakes.isPending}
            onExport={() =>
              narration.exportVideo.mutate(false, { onSuccess: ({ job_id }) => setJobId(job_id) })
            }
            starting={narration.exportVideo.isPending}
            job={job.data}
            error={narration.exportVideo.error?.message ?? null}
            narratedUrl={jobId ? narratedVideoUrl(view, jobId) : view.export_url}
          />
        </aside>
      </div>
    </PageShell>
  );
}

/** "rebased: N kept, M left out", with the left-out list behind a toggle. */
function RebaseNote({ result, onClose }: { result: RebaseResult; onClose: () => void }) {
  const { text, dropped } = rebaseSummary(result);
  return (
    <div className="flex items-start gap-2 font-mono text-xs text-text-muted">
      {dropped.length ? (
        <details>
          <summary className="cursor-pointer">{text}</summary>
          <ul className="mt-1 space-y-0.5 pl-4">
            {dropped.map((d) => (
              <li key={`${d.kind}:${d.round ?? ""}:${d.id}`}>{droppedLabel(d)}</li>
            ))}
          </ul>
        </details>
      ) : (
        <span>{text}</span>
      )}
      <Button size="sm" variant="ghost" onClick={onClose}>
        ok
      </Button>
    </div>
  );
}
