// What Heinzels made for their person (`hz heinzel artifacts`, ADR 0238), and what the person's hand changes of it.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import type { Full } from "@/heinzel/jobs/types";
import { HEARTBEAT } from "@/lib/refreshFeedback";

export type Made = Full<components["schemas"]["ArtifactCard"]>;
export type Place = Made["artifact"]["places"][number];
export type Size = Made["artifact"]["size"];

/** Cards with the same artifact id can belong to different Heinzels. */
export const madeId = ({ session_id, artifact }: Made) => JSON.stringify([session_id, artifact.artifact_id]);

/** What one press changes; what is left out stays. */
export type Change = { title?: string; place?: "today" | "top" | "both"; size?: Size; order?: number };

const RESTING_MS = 30_000;

/** `of`: only what this Heinzel made, for one that lives on another computer. */
export const useMade = (of?: string) =>
  useQuery({
    queryKey: keys.heinzel.artifactsOf(of),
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
    queryKey: keys.heinzel.artifactValue(session_id, artifact.artifact_id, saved_at),
    enabled: !makes_itself,
    queryFn: () =>
      unwrap(
        api.GET("/heinzel/artifact-value", {
          params: { query: { session_id, artifact_id: artifact.artifact_id } },
        }),
      ),
    // A new version is on its way: what stood there stays until then.
    placeholderData: (data, previous) =>
      previous?.queryKey[2] === session_id && previous.queryKey[3] === artifact.artifact_id ? data : undefined,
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

/** How it looks on the person's iPhone, iPad and Mac; hz makes the same tree for them (ADR 0249). */
export const useDevicePreview = ({ session_id, artifact, saved_at }: Made) =>
  useQuery({
    queryKey: keys.heinzel.devicePreview(session_id, artifact.artifact_id, saved_at),
    queryFn: () =>
      unwrap(
        api.GET("/heinzel/device-preview", { params: { query: { session_id, artifact_id: artifact.artifact_id } } }),
      ),
    placeholderData: (data, previous) =>
      previous?.queryKey[2] === session_id && previous.queryKey[3] === artifact.artifact_id ? data : undefined,
    retry: false,
    refetchInterval: PAGE_SECONDS * 1000,
    meta: HEARTBEAT,
  });

/** The press that puts it on the devices as it was shown, or takes it off them. */
export function usePutOnDevices({ session_id, artifact, saved_at }: Made) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ design, on }: { design: string; on: boolean }) =>
      unwrap(
        api.POST("/heinzel/put-on-devices", {
          body: { session_id, artifact_id: artifact.artifact_id, design, on },
        }),
      ),
    onSuccess: (now) => {
      client.setQueryData(keys.heinzel.devicePreview(session_id, artifact.artifact_id, saved_at), now);
      void client.invalidateQueries({ queryKey: keys.heinzel.changes(session_id) });
    },
    onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.artifacts }),
  });
}

/** Ends what hz reads again by itself for a widget on the devices; the widget stays. */
export function useStopReadings({ session_id, artifact }: Made) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () =>
      unwrap(api.POST("/heinzel/stop-device-readings", { body: { session_id, artifact_id: artifact.artifact_id } })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.heinzel.changes(session_id) }),
    onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.artifacts }),
  });
}

type CardsView = {
  webkit?: { messageHandlers?: { heinzelWidgetCards?: { postMessage: (said: { changed: string[] }) => void } } };
};

/** Tells the Mac's app which cards on the devices are another now: its widget has no net and waits for the app. */
export function useTellTheApp() {
  const known = useRef<Map<string, string> | null>(null);
  const all = useMade().data;
  useEffect(() => {
    const app = (window as unknown as CardsView).webkit?.messageHandlers?.heinzelWidgetCards;
    if (!app || !all) return;
    const now = new Map(
      all
        .filter(({ artifact }) => artifact.places.includes("device"))
        .map(({ artifact, saved_at }) => [artifact.artifact_id, saved_at]),
    );
    const before = known.current;
    known.current = now;
    const changed = [...new Set([...now.keys(), ...(before?.keys() ?? [])])].filter(
      (id) => now.get(id) !== before?.get(id),
    );
    try {
      if (changed.length) app.postMessage({ changed });
    } catch {
      // The window closed while the page still ran; the next one tells it.
    }
  }, [all]);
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
