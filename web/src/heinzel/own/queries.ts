// When a Heinzel wakes itself, as the API gives it (`hz heinzel own-schedule`), and the presses on an entry.
import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { livesThere } from "@/api/there";
import { heinzelChanged } from "@/heinzel/changed";
import type { Full } from "@/heinzel/jobs/types";
import { HEARTBEAT } from "@/lib/refreshFeedback";

export type OwnTimes = Full<components["schemas"]["OwnTimes"]>;
export type OwnTime = OwnTimes["entries"][number];

const WORKING_MS = 2_000;
const RESTING_MS = 20_000;
/** So long before its next time hz asks as often as while it works: then the open chat shows a waking at once. */
const SOON_MS = 60_000;

/** Whether a moment comes within the next minute, or came just now and has not begun. */
export const comesSoon = (at: string | null | undefined, now = Date.now()) =>
  Boolean(at) && Math.abs(Date.parse(at as string) - now) < SOON_MS;

const pace = (times?: OwnTimes) =>
  times?.works || times?.entries.some(({ next_at }) => comesSoon(next_at)) ? WORKING_MS : RESTING_MS;

function mine(sessionId: string, answer: { session_id: string }): OwnTimes {
  if (answer.session_id !== sessionId) throw new Error("This schedule belongs to another Heinzel.");
  return answer as OwnTimes;
}

/** Its entries, asked again while its page is open: it changes them itself, also in a run nobody watches. */
export const readOwn = (sessionId: string) =>
  queryOptions({
    queryKey: keys.heinzel.ownSchedule(sessionId),
    queryFn: async () =>
      mine(sessionId, await unwrap(api.GET("/heinzel/own-schedule", { params: { query: { session_id: sessionId } } }))),
    enabled: !livesThere(sessionId),
    retry: false,
    refetchInterval: ({ state }) => (state.error ? false : pace(state.data)),
    meta: HEARTBEAT,
  });

export const useOwnSchedule = (sessionId: string) => useQuery(readOwn(sessionId));

export type OwnChange = "pause" | "resume" | "remove" | "sound" | "silent";
export function useChangeOwn(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ entry_id, change }: { entry_id: string; change: OwnChange }): Promise<OwnTimes> => {
      const body = { session_id: sessionId, entry_id };
      switch (change) {
        case "pause":
          return mine(
            sessionId,
            await unwrap(api.POST("/heinzel/pause-own-entry", { body: { ...body, until: "", why: "" } })),
          );
        case "resume":
          return mine(sessionId, await unwrap(api.POST("/heinzel/resume-own-entry", { body })));
        case "sound":
        case "silent":
          return mine(
            sessionId,
            await unwrap(api.POST("/heinzel/sound-own-entry", { body: { ...body, on: change === "sound" } })),
          );
        case "remove":
          return mine(sessionId, await unwrap(api.POST("/heinzel/drop-own-entry", { body })));
      }
    },
    onSuccess: async (now) => {
      // A read that began before the press must not bring back what stood before it.
      await client.cancelQueries({ queryKey: keys.heinzel.ownSchedule(sessionId) });
      client.setQueryData(keys.heinzel.ownSchedule(sessionId), now);
      void heinzelChanged(client, [sessionId], [keys.heinzel.ownSchedule(sessionId)]);
    },
    // The Heinzel may have changed or dropped it meanwhile: what stands now is shown before anything is pressed again.
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.ownSchedule(sessionId) }),
  });
}
