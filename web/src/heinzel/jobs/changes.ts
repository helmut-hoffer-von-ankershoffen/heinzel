// What changed about a Heinzel as the API gives it (`hz heinzel changes`), and the press that takes one change back.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import type { Full } from "./types";

export type HeinzelChanges = Full<components["schemas"]["HeinzelChanges"]>;
export type HeinzelChange = HeinzelChanges["changes"][number];

const RESTING_MS = 20_000;

function mine(sessionId: string, answer: { session_id: string }): HeinzelChanges {
  if (answer.session_id !== sessionId) throw new Error("These changes belong to another Heinzel.");
  return answer as HeinzelChanges;
}

/** The latest changes, asked again while its page is open; the chat asks once for each answer that changed something. */
export const useHeinzelChanges = (sessionId: string, follow = false) =>
  useQuery({
    queryKey: keys.heinzel.changes(sessionId),
    queryFn: async () =>
      mine(sessionId, await unwrap(api.GET("/heinzel/changes", { params: { query: { session_id: sessionId } } }))),
    retry: false,
    refetchInterval: ({ state }) => (follow && !state.error ? RESTING_MS : false),
    // The list the chat has may be from before this very answer.
    refetchOnMount: "always",
    meta: HEARTBEAT,
  });

/**
 * One press on Undo: it names every later change that goes with it, and the newest one of all, as they stood on the
 * screen. So a press that reaches hz much later does not undo what came since.
 */
export function useUndoChange(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ change_id, undo }: HeinzelChange) => {
      const also = undo?.also.map((one) => one.change_id) ?? [];
      const shown = client.getQueryData<HeinzelChanges>(keys.heinzel.changes(sessionId));
      const body = { session_id: sessionId, change_id, also, newest: shown?.changes[0]?.change_id ?? change_id };
      return mine(sessionId, await unwrap(api.POST("/heinzel/undo-change", { body })));
    },
    onSuccess: async (now) => {
      // A read that began before the press must not bring back what stood before it.
      await client.cancelQueries({ queryKey: keys.heinzel.changes(sessionId) });
      client.setQueryData(keys.heinzel.changes(sessionId), now);
      void client.invalidateQueries({ queryKey: keys.heinzel.jobs(sessionId) });
      void client.invalidateQueries({ queryKey: keys.heinzel.ownSchedule(sessionId) });
      void client.invalidateQueries({ queryKey: keys.heinzel.artifacts });
      void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
      void client.invalidateQueries({ queryKey: keys.heinzel.sessions });
    },
    // Something may have changed since: what stands now is shown before anything is pressed again.
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.changes(sessionId) }),
  });
}
