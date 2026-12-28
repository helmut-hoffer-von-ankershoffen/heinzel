// What Heinzels made for their person (`hz heinzel artifacts`, ADR 0238), and what the person's hand changes of it.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import type { Full } from "@/heinzel/jobs/types";
import { HEARTBEAT } from "@/lib/refreshFeedback";

export type Made = Full<components["schemas"]["ArtifactCard"]>;
export type Place = Made["artifact"]["places"][number];
export type Size = Made["artifact"]["size"];

/** What one press changes; what is left out stays. */
export type Change = { title?: string; place?: "today" | "top" | "both"; size?: Size; order?: number };

const RESTING_MS = 30_000;

/** `of`: only what this Heinzel made, for one that lives on another computer. */
export const useMade = (of?: string) =>
  useQuery({
    queryKey: of ? keys.heinzel.artifactsOf(of) : keys.heinzel.artifacts,
    queryFn: async () =>
      (await unwrap(api.GET("/heinzel/artifacts", of ? { params: { query: { session_id: of } } } : {})))
        .artifacts as Made[],
    retry: false,
    refetchInterval: ({ state }) => (state.error ? false : RESTING_MS),
    meta: HEARTBEAT,
  });

const EVERY_SECONDS = 300;
const PAGE_SECONDS = 60;

/** What one of them says now; hz reads it. A widget whose value the app makes itself is not asked for. */
export function useMadeValue({ session_id, artifact, saved_at, makes_itself }: Made) {
  return useQuery({
    queryKey: keys.heinzel.artifactValue(artifact.artifact_id, saved_at),
    enabled: !makes_itself,
    queryFn: () =>
      unwrap(
        api.GET("/heinzel/artifact-value", {
          params: { query: { session_id, artifact_id: artifact.artifact_id } },
        }),
      ),
    // A new version is on its way: what stood there stays until then.
    placeholderData: keepPreviousData,
    retry: false,
    // Of a page hz keeps the values itself; to ask for them costs nothing, and a new one shows soon after its hour.
    refetchInterval: (artifact.shows.kind === "page" ? PAGE_SECONDS : (artifact.every ?? EVERY_SECONDS)) * 1000,
    meta: HEARTBEAT,
  });
}

/** The ones that stand in one place, in their order. */
export const useMadeAt = (place: Place): Made[] =>
  (useMade().data ?? []).filter(({ artifact }) => artifact.places.includes(place));

/** The person's answer to what a page waits for: calls hz repeats, and what it tells them of. */
export function useAnswerMade({ session_id, artifact, version }: Made) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (yes: boolean) =>
      (
        await unwrap(
          api.POST("/heinzel/answer-artifact", {
            body: { session_id, artifact_id: artifact.artifact_id, version, yes },
          }),
        )
      ).artifacts,
    onSuccess: (now) => {
      client.setQueryData(keys.heinzel.artifacts, now);
      void client.invalidateQueries({ queryKey: keys.heinzel.changes(session_id) });
    },
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.artifacts }),
  });
}

/** A change by hand, or `null` to take it away for good (Undo on the Heinzel's page brings it back). */
export function useChangeMade({ session_id, artifact }: Made) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (change: Change | null) => {
      const which = { session_id, artifact_id: artifact.artifact_id };
      const now = change
        ? await unwrap(api.POST("/heinzel/change-artifact", { body: { ...which, title: "", ...change } }))
        : await unwrap(api.POST("/heinzel/remove-artifact", { body: which }));
      return now.artifacts;
    },
    onSuccess: async (now) => {
      // A read that began before the press must not bring back what stood before it.
      await client.cancelQueries({ queryKey: keys.heinzel.artifacts, exact: true });
      client.setQueryData(keys.heinzel.artifacts, now);
      void client.invalidateQueries({ queryKey: keys.heinzel.changes(session_id) });
    },
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.artifacts }),
  });
}
