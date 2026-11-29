import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef } from "react";
import { getChapters, putChapters, resetChapters } from "@/api/narration";
import { withOffsets } from "@/lib/bodyPreview";
import {
  chaptersView,
  dropChapter,
  editsOfView,
  mapFromViews,
  restoreChapter,
  splitChapter,
  validateChapters,
  type ChapterEditsFile,
  type ChapterMap,
} from "@/lib/chapterEdits";
import type { ChaptersView, HookView, TargetRef } from "@/types/narration";
import type { ChapterEdits, NarrationHistory } from "./useEditHistory";
import { hookErrorState, messageOf } from "./useHookPicks";

/** What the chapter rules read: the map rebuilt from the views, and the edits file as it stands. */
export interface ChapterRules {
  jm: ChapterMap;
  /** The edits file with `chapters` (default: the current ones) and the hook's picks. */
  file: (chapters?: ChapterEdits) => ChapterEditsFile;
}

/**
 * The body chapters of a joined video (`GET /chapters`) and their edits.
 * Only fetched once the hook exists (the chapters live in the same edits
 * file). A v2 map answers `editable: false` (read only, with the note).
 *
 * Every change runs through the pure rules first (`lib/chapterEdits.ts`):
 * the view updates at once (optimistic) and one PUT saves the whole
 * `chapters` part; the server's answer is a step of the page's one undo
 * history (shared with the hook, D32). Each op resolves to the refusal or
 * error message (null = saved).
 */
export function useChapterEdits(
  target: TargetRef,
  history: NarrationHistory,
  hook: HookView | undefined,
) {
  const qc = useQueryClient();
  const queryKey = ["narration", target.kind, target.key, "chapters"];
  const storyboardKey = ["narration", target.kind, target.key, "storyboard"];
  // The last view the server sent (an optimistic one may not know a trimmed-away kill).
  const serverRef = useRef<ChaptersView | null>(null);

  const query = useQuery({
    queryKey,
    queryFn: async () => {
      const v = await getChapters(target);
      serverRef.current = v;
      return v;
    },
    enabled: !!hook,
    retry: false,
  });
  const view = query.data;
  const editable = !!view?.editable;

  const seededRef = useRef(false);
  useEffect(() => {
    if (view && !seededRef.current) {
      seededRef.current = true;
      history.seed("chapters", editsOfView(view));
    }
  }, [view, history]);

  const current = useMemo(() => (view ? editsOfView(view) : {}), [view]);
  const rules: ChapterRules | null = useMemo(() => {
    const server = serverRef.current ?? view;
    if (!view || !server || !editable) return null;
    const jm = mapFromViews(server, hook);
    const picks = (hook?.picks ?? []).map(({ id, chapter_id, start_s, end_s }) => ({
      id,
      chapter_id,
      start_s,
      end_s,
    }));
    return {
      jm,
      file: (chapters = current) => ({
        base_digest: view.base_digest,
        hook: { picks },
        chapters,
      }),
    };
  }, [view, hook, editable, current]);

  /** The view the server will answer, computed here so an edit shows at once. */
  const optimistic = (prev: ChaptersView, chapters: ChapterEdits): ChaptersView | null => {
    if (!rules) return null;
    try {
      return {
        ...chaptersView(rules.jm, rules.file(chapters), prev.base_digest),
        stale_edits: prev.stale_edits,
        edits_digest: prev.edits_digest,
      };
    } catch {
      return null; // the server says why
    }
  };

  const onSaved = (next: ChaptersView) => {
    serverRef.current = next;
    qc.setQueryData(queryKey, next);
    void qc.invalidateQueries({ queryKey: storyboardKey, exact: true });
  };

  const save = useMutation({
    mutationFn: (chapters: ChapterEdits) => putChapters(target, { chapters }),
    onMutate: async (chapters) => {
      await qc.cancelQueries({ queryKey, exact: true });
      const previous = qc.getQueryData<ChaptersView>(queryKey);
      const next = previous ? optimistic(previous, chapters) : null;
      if (next) qc.setQueryData(queryKey, next);
      return { previous };
    },
    onError: (_err, _chapters, context) => {
      if (context?.previous) qc.setQueryData(queryKey, context.previous);
    },
    onSuccess: onSaved,
  });

  const discard = useMutation({
    mutationFn: () => resetChapters(target),
    onSuccess: (next) => {
      onSaved(next);
      save.reset();
    },
  });

  /** Check, clamp and save a whole `chapters` part (one undo step). */
  async function apply(chapters: ChapterEdits): Promise<string | null> {
    if (!rules) return view?.note ?? "chapters are not loaded yet";
    let clean: ChapterEdits;
    try {
      clean = validateChapters(rules.jm, chapters, rules.file());
    } catch (err) {
      return err instanceof Error ? err.message : String(err);
    }
    try {
      const next = await save.mutateAsync(clean);
      history.record("chapters", editsOfView(next));
      return null;
    } catch (err) {
      return messageOf(err);
    }
  }

  /** Run a pure rule on the current edits file; a refusal is its message. */
  function run(op: (r: ChapterRules) => ChapterEdits): Promise<string | null> {
    if (!rules) return Promise.resolve(view?.note ?? "chapters are not loaded yet");
    let next: ChapterEdits;
    try {
      next = op(rules);
    } catch (err) {
      return Promise.resolve(err instanceof Error ? err.message : String(err));
    }
    return apply(next);
  }

  const { error, stale, broken } = hookErrorState(
    query.error,
    save.error ?? discard.error,
    !!view?.stale_edits,
  );

  return {
    query,
    view,
    editable,
    rules,
    /** Set one piece's offsets (already clamped by the lane). */
    trim: (round: string, pieceId: string, startS: number, endS: number) =>
      apply(withOffsets(current, round, pieceId, startS, endS)),
    /** Cut the piece at recording second `recT`. */
    split: (round: string, pieceId: string, recT: number) =>
      run((r) => splitChapter(r.jm, r.file(), round, pieceId, recT).chapters),
    drop: (round: string, pieceId: string) =>
      run((r) => dropChapter(r.jm, r.file(), round, pieceId).chapters),
    restore: (round: string, pieceId: string) =>
      run((r) => restoreChapter(r.jm, r.file(), round, pieceId).chapters),
    /** A whole `chapters` part (the storyboard JSON write). */
    apply,
    /** Save the step the history moved to; `back` moves it back on a refusal. */
    saveStep: (chapters: ChapterEdits, back: () => void) =>
      save.mutate(chapters, { onError: back }),
    /** DELETE /chapters; resolves to the chapters part after it (no history step). */
    /** Take a view the server sent elsewhere (a rebase): shown, errors cleared; its chapters part. */
    adoptView: (next: ChaptersView): ChapterEdits => {
      onSaved(next);
      save.reset();
      discard.reset();
      return editsOfView(next);
    },
    discardChapters: async (): Promise<ChapterEdits> => editsOfView(await discard.mutateAsync()),
    saving: save.isPending || discard.isPending,
    error,
    stale,
    broken,
  };
}
