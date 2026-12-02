import { useCallback, useEffect, useRef } from "react";
import type { AudioContextHandle } from "@/hooks/useAudioContext";
import { regionLevelAt, scheduleFrom, scheduleSfxFrom, type SfxTiming } from "@/lib/mixSchedule";
import type { NarrationSession, SfxCue, SfxSound } from "@/types/narration";

interface Graph {
  gameGain: GainNode;
  duckGain: GainNode;
  narrBus: GainNode;
  analyser: AnalyserNode;
}

// createMediaElementSource may be called once per element, ever.
const sources = new WeakMap<HTMLVideoElement, MediaElementAudioSourceNode>();
const graphs = new WeakMap<HTMLVideoElement, Graph>();

function buildGraph(ctx: AudioContext, video: HTMLVideoElement): Graph {
  const existing = graphs.get(video);
  if (existing && existing.gameGain.context === ctx) return existing;
  let source = sources.get(video);
  if (!source || source.context !== ctx) {
    source = ctx.createMediaElementSource(video);
    sources.set(video, source);
  }
  const gameGain = ctx.createGain();
  const duckGain = ctx.createGain();
  const narrBus = ctx.createGain();
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 1024;
  source.disconnect();
  source.connect(gameGain).connect(duckGain).connect(ctx.destination);
  narrBus.connect(analyser);
  const graph = { gameGain, duckGain, narrBus, analyser };
  graphs.set(video, graph);
  return graph;
}

function setBus(ctx: AudioContext, g: Graph, on: boolean) {
  try {
    if (on) g.narrBus.connect(ctx.destination);
    else g.narrBus.disconnect(ctx.destination);
  } catch {
    // already in the wanted state
  }
}

interface Options {
  video: HTMLVideoElement | null;
  session: NarrationSession | undefined;
  buffers: Map<string, AudioBuffer>;
  /** false while recording: takes go silent, game audio stays. */
  enabled: boolean;
  /** The page's context (so decoded buffers and the graph agree). */
  audio: AudioContextHandle;
  /** The SFX lane (narration mode): its cues, the decoded sounds and their timings. */
  sfx?: SfxCue[];
  sfxBuffers?: Map<string, AudioBuffer>;
  library?: SfxSound[];
}

/** What the scheduler needs per sound: its hit and the decoded length. */
function timings(
  library: SfxSound[] | undefined,
  buffers: Map<string, AudioBuffer> | undefined,
): Map<string, SfxTiming> {
  const out = new Map<string, SfxTiming>();
  for (const s of library ?? []) {
    const buf = buffers?.get(s.kind);
    if (buf) out.set(s.kind, { hitS: s.hit_s, durationS: buf.duration });
  }
  return out;
}

declare global {
  interface Window {
    __mixPreview?: { scheduled: number; duck: number };
  }
}

/**
 * Full-mix preview in the browser: the video's own audio through
 * game-gain + ducking, every unmuted take as a scheduled buffer source,
 * every unmuted sfx cue as one too (after the region gain, before the
 * duck, like the export). An approximation of the export, which stays
 * the reference.
 */
export function useMixPreview({
  video,
  session,
  buffers,
  enabled,
  audio,
  sfx,
  sfxBuffers,
  library,
}: Options) {
  const { ctx, ensure } = audio;

  // Latest inputs, read by the long-lived listeners.
  const live = useRef({ session, buffers, enabled, sfx, sfxBuffers, library });
  live.current = { session, buffers, enabled, sfx, sfxBuffers, library };
  const reschedule = useRef<() => void>(() => {});

  useEffect(() => {
    if (!video || !ctx) return;
    const g = buildGraph(ctx, video);
    const active = new Set<AudioBufferSourceNode>();
    let raf = 0;
    let scheduled = 0;

    const stopAll = () => {
      for (const s of active) {
        try {
          s.stop();
        } catch {
          // already stopped
        }
        s.disconnect();
      }
      active.clear();
      scheduled = 0;
    };

    const syncBus = () => setBus(ctx, g, live.current.enabled);

    const playing = () => !video.paused && !video.ended;

    const schedule = () => {
      stopAll();
      const { session: s, buffers: bufs, enabled: on } = live.current;
      if (!s || !on || !playing()) return;
      const rate = video.playbackRate || 1;
      for (const p of scheduleFrom(s.takes, video.currentTime)) {
        const take = s.takes.find((t) => t.id === p.takeId);
        const buf = take && bufs.get(take.media);
        if (!take || !buf) continue;
        const src = ctx.createBufferSource();
        src.buffer = buf;
        src.playbackRate.value = rate;
        const takeGain = ctx.createGain();
        takeGain.gain.value = p.gain;
        src.connect(takeGain).connect(g.narrBus);
        src.onended = () => {
          active.delete(src);
          src.disconnect();
        };
        src.start(ctx.currentTime + p.whenS / rate, p.offsetS, p.durationS);
        active.add(src);
        scheduled += 1;
      }
      const { sfx: cues, sfxBuffers: sb, library: lib } = live.current;
      if (!cues?.length || !sb) return;
      for (const p of scheduleSfxFrom(cues, timings(lib, sb), video.currentTime)) {
        const buf = sb.get(p.kind);
        if (!buf) continue;
        const src = ctx.createBufferSource();
        src.buffer = buf;
        src.playbackRate.value = rate;
        const gain = ctx.createGain();
        gain.gain.value = p.gain;
        src.connect(gain).connect(g.duckGain);
        src.onended = () => {
          active.delete(src);
          src.disconnect();
        };
        src.start(ctx.currentTime + p.whenS / rate, p.offsetS);
        active.add(src);
      }
    };
    reschedule.current = schedule;

    const buf = new Float32Array(g.analyser.fftSize);
    const tick = () => {
      const mix = live.current.session?.mix;
      const regions = live.current.session?.game_regions ?? [];
      if (mix) {
        g.analyser.getFloatTimeDomainData(buf);
        let sum = 0;
        for (const v of buf) sum += v * v;
        const rms = Math.sqrt(sum / buf.length);
        const loud = rms > mix.duck_threshold;
        // While recording the takes are silent, so the game must not duck for them.
        const target = loud && live.current.enabled ? 1 / mix.duck_ratio : 1;
        const ms = loud ? mix.duck_attack_ms : mix.duck_release_ms;
        g.duckGain.gain.setTargetAtTime(target, ctx.currentTime, Math.max(ms / 1000 / 3, 0.001));
        g.gameGain.gain.setTargetAtTime(
          regionLevelAt(regions, mix.game_gain, video.currentTime),
          ctx.currentTime,
          0.02,
        );
        g.narrBus.gain.value = mix.narration_gain;
        window.__mixPreview = { scheduled, duck: g.duckGain.gain.value };
      }
      raf = requestAnimationFrame(tick);
    };

    const onPlay = () => {
      if (ctx.state === "suspended") void ctx.resume();
      syncBus();
      schedule();
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(tick);
    };
    const onStop = () => {
      cancelAnimationFrame(raf);
      stopAll();
      g.duckGain.gain.setTargetAtTime(1, ctx.currentTime, 0.02);
    };
    const onSeek = () => schedule();

    video.addEventListener("play", onPlay);
    video.addEventListener("pause", onStop);
    video.addEventListener("ended", onStop);
    video.addEventListener("seeked", onSeek);
    video.addEventListener("ratechange", onSeek);
    syncBus();
    if (playing()) onPlay();

    return () => {
      video.removeEventListener("play", onPlay);
      video.removeEventListener("pause", onStop);
      video.removeEventListener("ended", onStop);
      video.removeEventListener("seeked", onSeek);
      video.removeEventListener("ratechange", onSeek);
      cancelAnimationFrame(raf);
      stopAll();
      setBus(ctx, g, false);
      reschedule.current = () => {};
    };
  }, [video, ctx]);

  // First play is the user gesture that creates the context.
  useEffect(() => {
    if (!video) return;
    const onPlay = () => void ensure();
    video.addEventListener("play", onPlay);
    return () => video.removeEventListener("play", onPlay);
  }, [video, ensure]);

  // Edits, new buffers or the recording toggle while playing.
  const takes = session?.takes;
  useEffect(() => {
    if (!video || !ctx) return;
    const g = graphs.get(video);
    if (g) setBus(ctx, g, enabled);
    reschedule.current();
  }, [video, ctx, takes, buffers, enabled, sfx, sfxBuffers]);

  /** One sound on its own, now, through the game bus (the inspector's play). */
  const playSound = useCallback(
    (kind: string, volume: number) => {
      const c = ensure();
      const buf = live.current.sfxBuffers?.get(kind);
      if (!buf) return;
      const src = c.createBufferSource();
      src.buffer = buf;
      const gain = c.createGain();
      gain.gain.value = volume;
      const g = video ? graphs.get(video) : undefined;
      src.connect(gain).connect(g && g.duckGain.context === c ? g.duckGain : c.destination);
      src.onended = () => src.disconnect();
      src.start();
    },
    [ensure, video],
  );

  return { ctx, ensure, playSound };
}
