import { useQuery } from "@tanstack/react-query";
import { getSfxLibrary } from "@/api/narration";
import type { SfxSound } from "@/types/narration";

/** The sounds the SFX lane can place; one fetch per page, never refetched. */
export function useSfxLibrary(enabled = true) {
  return useQuery<SfxSound[]>({
    queryKey: ["narration", "sfx-library"],
    queryFn: getSfxLibrary,
    enabled,
    staleTime: Infinity,
  });
}
