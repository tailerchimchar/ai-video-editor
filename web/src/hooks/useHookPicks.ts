import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useRef } from "react";
import { ApiError, errorMessage } from "@/api/client";
import { getHook, putHook, resetHook } from "@/api/narration";
import { optimisticView, toClips, type TrackClip } from "@/lib/hookTrack";
import type { HookPickView, HookView, TargetRef } from "@/types/narration";
import type { NarrationHistory } from "./useEditHistory";

/** The 409 (and edits made on an older map), for the hook and the chapters alike. */
export const STALE_EDITS_MESSAGE = "the video was re-joined since these changes: discard or rebase";
export const STALE_HOOK_MESSAGE = STALE_EDITS_MESSAGE;

/**
 * The hook track of a joined video: the `HookView` query plus the edits.
 * A 404 (an old map without a hook block) is not an error: `isHookless`.
 *
 * `setPicks` shows the new track at once (`optimisticView`) and saves it;
 * every saved track is a step of the page's one undo history (shared with
 * the chapters, D32); the page's undo / redo save a step through
 * `saveStep`. `rendered` is every pick this page has seen
 * with a rendered piece, so a deleted one can still be named and put back.
 */
export function useHookPicks(target: TargetRef, history: NarrationHistory) {
  const qc = useQueryClient();
  const queryKey = ["narration", target.kind, target.key, "hook"];
  const storyboardKey = ["narration", target.kind, target.key, "storyboard"];
  const chaptersKey = ["narration", target.kind, target.key, "chapters"];

  const hook = useQuery({ queryKey, queryFn: () => getHook(target), retry: false });
  const isHookless = hook.error instanceof ApiError && hook.error.status === 404;

  // Every pick seen, by id (kept across edits so a deleted pick keeps its base window).
  const knownRef = useRef(new Map<string, HookPickView>());
  const seededRef = useRef(false);
  const view = hook.data;
  const known = useMemo(() => {
    for (const p of view?.picks ?? []) knownRef.current.set(p.id, p);
    if (view && !seededRef.current) {
      seededRef.current = true;
      history.seed("picks", toClips(view));
    }
    return [...knownRef.current.values()];
  }, [view]);
  const extra = useMemo(
    () => known.filter((p) => !view?.picks.some((q) => q.id === p.id)),
    [known, view],
  );
  const rendered = useMemo(() => known.filter((p) => p.video_start_s !== null), [known]);

  const onSaved = (next: HookView) => {
    qc.setQueryData(queryKey, next);
    void qc.invalidateQueries({ queryKey: storyboardKey, exact: true });
    // which chapters the hook uses changed (drop / split refusals)
    void qc.invalidateQueries({ queryKey: chaptersKey, exact: true });
  };

  const save = useMutation({
    mutationFn: (picks: TrackClip[]) => putHook(target, { picks }),
    onMutate: async (picks) => {
      await qc.cancelQueries({ queryKey, exact: true });
      const previous = qc.getQueryData<HookView>(queryKey);
      const next = previous ? optimisticView(previous, picks, extra) : null;
      if (next) qc.setQueryData(queryKey, next);
      return { previous };
    },
    onError: (_err, _picks, context) => {
      if (context?.previous) qc.setQueryData(queryKey, context.previous);
    },
    onSuccess: onSaved,
  });

  const discard = useMutation({
    mutationFn: () => resetHook(target),
    onSuccess: (next) => {
      onSaved(next);
      save.reset();
    },
  });

  /** Save a new track (one undo step). Resolves to the error message, or null. */
  async function setPicks(picks: TrackClip[]): Promise<string | null> {
    try {
      const next = await save.mutateAsync(picks);
      history.record("picks", toClips(next));
      return null;
    } catch (err) {
      return messageOf(err);
    }
  }

  /** Save the step the history moved to; `back` moves the history back on a refusal. */
  function saveStep(picks: TrackClip[], back: () => void) {
    save.mutate(picks, { onError: back });
  }

  /** Discard the hook edits (DELETE /hook); resolves to the rendered track (no history step). */
  async function discardPicks(): Promise<TrackClip[]> {
    return toClips(await discard.mutateAsync());
  }

  /** Take a view the server sent elsewhere (a rebase): shown, errors cleared; the track for the history. */
  function adoptView(next: HookView): TrackClip[] {
    onSaved(next);
    save.reset();
    discard.reset();
    return toClips(next);
  }

  const { error, stale, broken } = hookErrorState(
    hook.error,
    save.error ?? discard.error,
    !!view?.stale_edits,
  );

  return {
    hook,
    view,
    isHookless,
    /** Picks the view no longer has (deleted), for base windows. */
    extra,
    rendered,
    setPicks,
    saveStep,
    discardPicks,
    adoptView,
    saving: save.isPending || discard.isPending,
    error,
    /** The error is the 409: the answer is to discard all (the page's `discardAll`). */
    stale,
    /** The hook could not be read (an unreadable edits file): discard is the way out. */
    broken,
  };
}

/**
 * The page's hook error line. A 404 on the hook query is an old map (no
 * hook data), not an error; any other query error shows (an unreadable
 * edits file is a 422) and is `broken`; a 409 on a save, or edits made on
 * an older map, are `stale`. Both offer discard.
 */
export function hookErrorState(
  queryError: unknown,
  failure: unknown,
  staleEdits: boolean,
): { error: string | null; stale: boolean; broken: boolean } {
  const stale = (failure instanceof ApiError && failure.status === 409) || staleEdits;
  if (stale) return { error: STALE_EDITS_MESSAGE, stale, broken: false };
  if (failure) return { error: messageOf(failure), stale, broken: false };
  const broken = !!queryError && !(queryError instanceof ApiError && queryError.status === 404);
  return { error: broken ? messageOf(queryError) : null, stale, broken };
}

export function messageOf(err: unknown): string {
  if (err instanceof ApiError && err.status === 409) return STALE_EDITS_MESSAGE;
  return errorMessage(err);
}
