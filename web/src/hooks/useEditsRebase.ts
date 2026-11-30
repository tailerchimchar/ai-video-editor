import { useMutation, useQueryClient } from "@tanstack/react-query";
import { errorMessage } from "@/api/client";
import { rebaseEdits } from "@/api/narration";
import type { DroppedEdit, RebaseResult, TargetRef } from "@/types/narration";

/**
 * Rebase on 409 (spec §4.9): `POST /edits/rebase` carries the saved edits
 * over to the current join, keeping what still resolves. The page hands the
 * answer to the hook and chapter hooks (`adoptView`) and records one history
 * step; the storyboard is refetched here.
 */
export function useEditsRebase(target: TargetRef) {
  const qc = useQueryClient();
  const storyboardKey = ["narration", target.kind, target.key, "storyboard"];
  const mutation = useMutation({
    mutationFn: () => rebaseEdits(target),
    onSuccess: () => void qc.invalidateQueries({ queryKey: storyboardKey, exact: true }),
  });
  return {
    rebase: () => mutation.mutateAsync(),
    rebasing: mutation.isPending,
    error: mutation.error ? errorMessage(mutation.error) : null,
  };
}

/** "rebased: N kept, M left out" and the edits left out. */
export function rebaseSummary(r: Pick<RebaseResult, "kept" | "dropped">): {
  text: string;
  dropped: DroppedEdit[];
} {
  return { text: `rebased: ${r.kept} kept, ${r.dropped.length} left out`, dropped: r.dropped };
}

/** One line of the left-out list. */
export function droppedLabel(d: DroppedEdit): string {
  const what =
    d.kind === "hook" ? `hook clip ${d.id}` : `chapter ${d.id}${d.round ? ` (${d.round})` : ""}`;
  return `${what}: ${d.reason}`;
}
