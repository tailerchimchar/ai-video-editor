import { useEffect, useRef, useState } from "react";
import {
  bodyTimeOf,
  enterSegment,
  locate,
  seekSegments,
  stepAt,
  type PreviewAction,
  type Segment,
} from "@/lib/bodyPreview";

interface Options {
  video: HTMLVideoElement | null;
  /** `bodySegments` of the chapter view shown (empty = no chapters). */
  segs: Segment[];
  /** Chapter edits are pending: walk the segments while playing. */
  active: boolean;
  /** A take is being recorded: a hold stops it instead of playing on. */
  recording: boolean;
  /** Called when a hold stopped a take. */
  onHoldStoppedTake: () => void;
}

/** Our own seek lands within this of its target: not the owner's. */
const OWN_SEEK_S = 0.05;

/**
 * Plays the body as the chapter edits will render it (D20, D23, D39): while
 * the video plays, footage the edits trimmed away is skipped (a seek), and
 * footage an extend adds is a hold (paused on one frame, so silent) for its
 * length. `seekBody` seeks to a lane second (body seconds, before the hook's
 * shift); `holdLaneS` is the lane second of the hold the player is in, else
 * null. The decisions are pure (`lib/bodyPreview.ts`); this only drives the
 * `<video>`.
 */
export function useBodyPreview({ video, segs, active, recording, onHoldStoppedTake }: Options) {
  const [holdLaneS, setHoldLaneS] = useState<number | null>(null);
  const live = useRef({ segs, active, recording, onHoldStoppedTake });
  live.current = { segs, active, recording, onHoldStoppedTake };
  const index = useRef(-1);
  const hold = useRef<{ timer: number | null; index: number; laneS: number } | null>(null);
  const ownSeek = useRef<number | null>(null);

  function seekTo(v: HTMLVideoElement, s: number) {
    ownSeek.current = s;
    v.currentTime = s;
  }

  function clearHold() {
    if (!hold.current) return;
    if (hold.current.timer !== null) window.clearTimeout(hold.current.timer);
    hold.current = null;
    setHoldLaneS(null);
  }

  function startHold(v: HTMLVideoElement, i: number, frame: number, holdS: number, laneS: number) {
    clearHold();
    const resume = !v.paused && !live.current.recording;
    const stoppedTake = live.current.recording;
    index.current = i;
    v.pause(); // also ends a take being recorded: no recording over footage the mp4 lacks
    seekTo(v, frame);
    setHoldLaneS(laneS);
    const timer = resume
      ? window.setTimeout(() => {
          hold.current = null;
          setHoldLaneS(null);
          const next = enterSegment(live.current.segs, i + 1);
          run(v, next);
          if (next.kind === "seek" || next.kind === "enter") void v.play();
        }, holdS * 1000)
      : null;
    hold.current = { timer, index: i, laneS };
    if (stoppedTake) live.current.onHoldStoppedTake();
  }

  function run(v: HTMLVideoElement, a: PreviewAction) {
    const { segs: ss } = live.current;
    if (a.kind === "enter") index.current = a.index;
    else if (a.kind === "seek") {
      index.current = a.index;
      seekTo(v, a.videoS);
    } else if (a.kind === "hold") {
      startHold(v, a.index, a.videoS, a.holdS, ss[a.index]?.ls ?? 0);
    }
  }

  useEffect(() => {
    if (!video) return;
    let raf = 0;
    const tick = () => {
      const { segs: ss, active: on } = live.current;
      if (!on || video.paused || hold.current) return;
      run(video, stepAt(ss, index.current, video.currentTime));
      if (!video.paused) raf = requestAnimationFrame(tick);
    };
    const onPlay = () => {
      if (hold.current) {
        // the owner pressed play during a hold: play on after it
        const i = hold.current.index;
        clearHold();
        const next = enterSegment(live.current.segs, i + 1);
        run(video, next);
      } else if (live.current.active) {
        run(video, locate(video.currentTime, live.current.segs));
      }
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(tick);
    };
    const onSeeked = () => {
      const own = ownSeek.current;
      ownSeek.current = null;
      if (own !== null && Math.abs(video.currentTime - own) < OWN_SEEK_S) return;
      clearHold(); // the owner seeked (native controls, take panel)
      if (live.current.active) run(video, locate(video.currentTime, live.current.segs));
    };
    video.addEventListener("play", onPlay);
    video.addEventListener("seeked", onSeeked);
    if (!video.paused) raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      video.removeEventListener("play", onPlay);
      video.removeEventListener("seeked", onSeeked);
    };
    // run / startHold read everything through refs
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [video]);

  // New edits: the index may point at another segment now.
  useEffect(() => {
    clearHold();
    index.current = -1;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [segs]);

  useEffect(() => () => clearHold(), []);

  /** Seek to lane second `b` (a hold pauses on its frame, and plays on after it if it was playing). */
  function seekBody(b: number) {
    if (!video) return;
    clearHold();
    const { segs: ss } = live.current;
    const at = seekSegments(b, ss);
    if (at.videoS === null) {
      video.currentTime = Math.max(0, b);
      return;
    }
    const s = ss[at.index];
    if (at.hold && s) {
      startHold(video, at.index, at.videoS, s.le - b, b);
      return;
    }
    index.current = at.index;
    seekTo(video, at.videoS);
  }

  /** The playhead in lane seconds (the hold's start during a hold); null in trimmed-away footage. */
  function playheadBodyS(): number | null {
    if (hold.current) return hold.current.laneS;
    if (!video) return null;
    const { segs: ss } = live.current;
    return ss.length ? bodyTimeOf(video.currentTime, ss) : video.currentTime;
  }

  return { seekBody, holdLaneS, holding: holdLaneS !== null, playheadBodyS };
}
