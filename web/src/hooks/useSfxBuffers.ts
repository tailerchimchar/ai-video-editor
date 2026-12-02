import { useEffect, useMemo, useRef, useState } from "react";
import { env } from "@/lib/env";
import type { SfxSound } from "@/types/narration";

/**
 * Decode each library sound once (keyed by kind) for the preview. The Map
 * is replaced only when a new buffer lands. Nothing without an AudioContext.
 */
export function useSfxBuffers(
  library: SfxSound[] | undefined,
  ctx: AudioContext | null,
): Map<string, AudioBuffer> {
  const buffersRef = useRef(new Map<string, AudioBuffer>());
  const inFlight = useRef(new Set<string>());
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!library || !ctx) return;
    for (const sound of library) {
      const { kind } = sound;
      if (buffersRef.current.has(kind) || inFlight.current.has(kind)) continue;
      inFlight.current.add(kind);
      void (async () => {
        try {
          const res = await fetch(`${env.apiBaseUrl}${sound.url}`);
          if (!res.ok) return;
          buffersRef.current.set(kind, await ctx.decodeAudioData(await res.arrayBuffer()));
          setTick((n) => n + 1);
        } catch {
          // Missing or undecodable sound: the cue is silent in the preview.
        } finally {
          inFlight.current.delete(kind);
        }
      })();
    }
  }, [library, ctx]);

  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => new Map(buffersRef.current), [tick]);
}
