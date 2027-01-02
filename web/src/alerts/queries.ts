// The alerts on the screen now (`hz heinzel alerts`), their three answers, and what a Heinzel may bring up (ADR 0245).
// hz tells the page through the notice stream that something came; `next` says when one comes back by itself.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { takeIn } from "@/api/overlay";
import type { components } from "@/api/schema";
import { tellOtherWindows } from "@/heinzel/changed";
import type { Full } from "@/heinzel/jobs/types";
import { HEARTBEAT } from "@/lib/refreshFeedback";

export type AlertsUp = Full<components["schemas"]["AlertsUp"]>;
export type AlertView = AlertsUp["up"][number];
export type AlertRights = Full<components["schemas"]["AlertRights"]>;
export type SnoozeMinutes = 5 | 10 | 15 | 30;
export type Answer = "open" | "later" | "got-it";

/** While something is up: the same key changes its words, and that alone is no new notice. */
const UP_MS = 5_000;
/** After a look that failed: nothing else would ask again, and what came just then would stay unseen. */
const FAILED_MS = 10_000;
/** A day at most: a longer timer than 24 days would fire at once. */
const LONGEST_MS = 86_400_000;

export function nextLook(data: AlertsUp | undefined, now = Date.now()): number | false {
  if (data?.up.length) return UP_MS;
  return data?.next ? Math.min(Math.max(Date.parse(data.next) - now + 100, 1_000), LONGEST_MS) : false;
}

export function useAlerts() {
  const client = useQueryClient();
  useEffect(() => {
    const again = () => void client.invalidateQueries({ queryKey: keys.heinzel.alerts });
    window.addEventListener("hz:notices", again);
    return () => window.removeEventListener("hz:notices", again);
  }, [client]);
  return useQuery({
    queryKey: keys.heinzel.alerts,
    queryFn: async () => (await unwrap(api.GET("/heinzel/alerts"))) as AlertsUp,
    retry: false,
    refetchOnWindowFocus: "always",
    refetchInterval: ({ state }) => (state.error ? FAILED_MS : nextLook(state.data)),
    meta: HEARTBEAT,
  });
}

type AlertAction =
  | { alert_ids: string[]; answer: Answer; minutes?: SnoozeMinutes; also_later?: string[] }
  | { alert_id: string; counter: number; button: number; version: number };

export function useAnswerAlerts() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (said: AlertAction) =>
      ("counter" in said
        ? await unwrap(api.POST("/heinzel/press-alert-button", { body: said }))
        : await unwrap(api.POST("/heinzel/answer-alerts", { body: said }))) as AlertsUp,
    onSuccess: async (now) => {
      await client.cancelQueries({ queryKey: keys.heinzel.alerts });
      client.setQueryData(keys.heinzel.alerts, now);
    },
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.alerts }),
  });
}

export const useAlertRights = (sessionId: string) =>
  useQuery({
    queryKey: keys.heinzel.alertRights(sessionId),
    queryFn: async () =>
      (await unwrap(api.GET("/heinzel/alert-rights", { params: { query: { session_id: sessionId } } }))) as AlertRights,
    retry: false,
  });

/** Whether what comes up for one right makes a sound. */
export function useAlertSound(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ right_id, on }: { right_id: string; on: boolean }) =>
      (await unwrap(
        api.POST("/heinzel/sound-alert-right", { body: { session_id: sessionId, right_id, on } }),
      )) as AlertRights,
    onSuccess: (now) => client.setQueryData(keys.heinzel.alertRights(sessionId), now),
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.alertRights(sessionId) }),
  });
}

export function useEndAlertRight(sessionId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (right_id: string) =>
      (await unwrap(
        api.POST("/heinzel/end-alert-right", { body: { session_id: sessionId, right_id } }),
      )) as AlertRights,
    onSuccess: async (now) => {
      await takeIn(client, keys.heinzel.alertRights(sessionId), now);
      tellOtherWindows([sessionId]);
      void client.invalidateQueries({ queryKey: keys.heinzel.alerts });
    },
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.alertRights(sessionId) }),
  });
}
