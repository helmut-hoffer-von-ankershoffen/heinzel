// What a Heinzel has going on beside its answer: commands (ADR 0224) and helpers (ADR 0228). Both come
// from one operation and become the same few facts here, so the line above the message box draws them alike.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useThere } from "@/api/there";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import type { CommandView } from "./types";

const WORKING_MS = 2_000;

export type Work = {
  id: string;
  kind: "command" | "helper";
  title: string;
  started: string;
  /** Null while it goes on. */
  ended: string | null;
  /** The newest thing it did or printed, or how it ended. */
  newest: string;
  /** What a helper brought, its first line; empty for a command. */
  found: string;
  /** An answer waits for it. */
  waited: boolean;
};

const workOf = ({ kind, id, name, started, ended, words, last, background }: CommandView): Work => ({
  id,
  kind,
  title: name,
  started,
  ended: ended ?? null,
  newest: ended ? words : last.trim(),
  found: kind === "helper" && ended ? last.trim() : "",
  waited: background === false,
});

/**
 * What goes on now and what has just ended. Asked every two seconds while an answer is written or something runs, and
 * else once after each answer (`newest`).
 */
export function useAtWork(sessionId: string, newest: string, answering: boolean) {
  const client = useQueryClient();
  const there = useThere(sessionId);
  const read = useQuery({
    queryKey: keys.heinzel.commands(sessionId, newest),
    queryFn: () => unwrap(api.GET("/heinzel/commands", { params: { query: { session_id: sessionId } } })),
    enabled: !there,
    placeholderData: (previous) => previous,
    retry: false,
    refetchInterval: ({ state }) =>
      !state.error && state.data && (answering || !!state.data.running?.length) ? WORKING_MS : false,
    meta: HEARTBEAT,
  });
  const stop = useMutation({
    mutationFn: (work: Work) =>
      unwrap(api.POST("/heinzel/command-stop", { body: { session_id: sessionId, command: work.id } })),
    onSuccess: async (now) => {
      // A read that began before the press must not bring back what was stopped.
      await client.cancelQueries({ queryKey: keys.heinzel.commands(sessionId, newest) });
      client.setQueryData(keys.heinzel.commands(sessionId, newest), now);
    },
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.commands(sessionId, newest) }),
  });
  const shown = read.data;
  return {
    /** hz has said what runs: only then can somebody say that nothing does. */
    known: shown !== undefined,
    running: (shown?.running ?? []).map(workOf),
    ended: (shown?.ended ?? []).map(workOf),
    stop,
  };
}
