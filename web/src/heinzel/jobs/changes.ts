// What changed about a Heinzel as the API gives it (`hz heinzel changes`), and the press that takes one change back.
import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { takeIn, takeInAll } from "@/api/overlay";
import type { components } from "@/api/schema";
import { heinzelChanged } from "@/heinzel/changed";
import { tookNews } from "@/heinzel/press";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import type { CardDone, Full, HeinzelJobs } from "./types";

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

/** A new message can take a change back that an older answer shows with its Undo: then those are read again. */
export function useChangesFollow(sessionId: string, newest: string) {
  const client = useQueryClient();
  const before = useRef(newest);
  useEffect(() => {
    if (newest === before.current) return;
    if (before.current) void client.invalidateQueries({ queryKey: keys.heinzel.changes(sessionId) });
    before.current = newest;
  }, [client, sessionId, newest]);
}

/** A card's result says it with the press; hz's own words for it come with the next read. */
const takenBack =
  ({ session_id: id, changes }: HeinzelChanges) =>
  (one: CardDone): CardDone => {
    const now = one.changes.map((each) => changes.find(({ change_id }) => change_id === each.change_id) ?? each);
    if (one.session_id !== id || now.length === 0) return one;
    if (!now.every(({ undone }) => undone)) return { ...one, changes: now };
    const back = changes.filter(({ undoes }) => now.some(({ change_id }) => undoes.includes(change_id)));
    const says = back.map(({ line }) => `${line.charAt(0).toLowerCase()}${line.slice(1)}`).join("; ");
    return { ...one, changes: now, stands: "undone", says };
  };

/** What the button had promised to say after a press. */
const pressedNow = ({ turn_id, session_id, done }: HeinzelChanges["offered"][number]): CardDone => ({
  ask_id: `undo ${turn_id}`,
  kind: "undo",
  turn_id,
  at: new Date().toISOString(),
  yes: true,
  about: "undo",
  session_id,
  name: "",
  look: null,
  did: "changed",
  says: done,
  stands: "so",
  changes: [],
});

/** hz refused an Undo, so the list on the screen is old, whatever news have come: it is there anew before the next one. */
async function lookAgain(client: QueryClient, sessionId: string) {
  void heinzelChanged(client, [sessionId]);
  await client.refetchQueries({ queryKey: keys.heinzel.changes(sessionId), exact: true });
}

/** Press the button hz put under an answer (ADR 0220): it names what it says, so an old one does nothing. */
export function useUndoOffered(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ turn_id, digest }: HeinzelChanges["offered"][number]) => {
      const body = { session_id: sessionId, turn_id, digest };
      return mine(sessionId, await unwrap(api.POST("/heinzel/undo-offered", { body })));
    },
    onSuccess: async (now, offer) => {
      void tookNews(client, now.news, [sessionId, offer.session_id], [keys.heinzel.changes(sessionId)]);
      await takeInAll<HeinzelJobs>(client, keys.heinzel.jobs(sessionId), (jobs) => ({
        ...jobs,
        done: [...(jobs.done ?? []), pressedNow(offer)],
      }));
      await takeIn(client, keys.heinzel.changes(sessionId), now);
      void client.invalidateQueries({ queryKey: keys.heinzel.jobs(sessionId) });
      void client.invalidateQueries({ queryKey: keys.heinzel.skills.all });
    },
    onError: () => lookAgain(client, sessionId),
  });
}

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
      void tookNews(client, now.news, [sessionId], [keys.heinzel.changes(sessionId)]);
      await takeInAll<HeinzelJobs>(client, keys.heinzel.jobsOfAll, (jobs) => ({
        ...jobs,
        done: jobs.done?.map(takenBack(now)) ?? [],
      }));
      await takeIn(client, keys.heinzel.changes(sessionId), now);
      void client.invalidateQueries({ queryKey: keys.heinzel.jobsOfAll });
      void client.invalidateQueries({ queryKey: keys.heinzel.artifacts });
    },
    // Something may have changed since: what stands now is shown before anything is pressed again.
    onError: () => lookAgain(client, sessionId),
  });
}
