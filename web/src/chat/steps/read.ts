// What the steps of an answer read: how far a running answer is, the same in each window, and the calls of one answer.
import { type UseQueryResult, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaAnswerDid, SchemaDoneCall, SchemaSessionSnapshot } from "@/api/schema";
import { authorityEpoch } from "@/api/token";
import { fetchTurnState } from "@/chat/UncertainTurnRecovery";
import type { Work } from "@/chat/WorkingLine";
import type { Language } from "@/i18n";
import { HEARTBEAT } from "@/lib/refreshFeedback";

/** How often a running answer is looked at, by each window. */
const LOOKS_MS = 2_000;
/** Between a word of the stream and the look it brings on: hz writes the step down just then, and several come at once. */
const SOON_MS = 150;

export type SoFar = {
  did: SchemaAnswerDid | null;
  /** When what is known was asked for. */
  asked: number;
};

/**
 * What a running answer has said and done so far. A window that waits for the stream asks as any other does, and at once
 * when the stream says that a step begins or ends; one that watches has it with the turn's state already.
 */
export function useSoFar(sessionId: string, work: Work): SoFar {
  const watches = work.did !== undefined;
  const read = useQuery({
    queryKey: keys.heinzel.chatTurnSoFar(sessionId, work.requestId, authorityEpoch()),
    queryFn: async ({ signal }) => {
      const asked = Date.now();
      const { did } = await fetchTurnState(sessionId, work.requestId, undefined, signal);
      return { did: did ?? null, asked };
    },
    enabled: !watches && work.turn !== null && !work.behind,
    refetchInterval: LOOKS_MS,
    placeholderData: (previous) => previous,
    retry: false,
    meta: HEARTBEAT,
  });
  if (watches) return { did: work.did ?? null, asked: work.asked ?? 0 };
  return read.data ?? { did: null, asked: 0 };
}

/** Looks at once when the stream has said something new of the steps, or took words back. */
export function useLooksAtOnce(sessionId: string, work: Work, writes: boolean) {
  const client = useQueryClient();
  const { requestId } = work;
  const told = work.did === undefined ? work : null; // each event of the stream makes a new one
  const last = useRef({ told, writes });
  useEffect(() => {
    if (!told || (last.current.told === told && last.current.writes === writes)) return;
    last.current = { told, writes };
    const timer = window.setTimeout(
      () =>
        void client.invalidateQueries({ queryKey: keys.heinzel.chatTurnSoFar(sessionId, requestId, authorityEpoch()) }),
      SOON_MS,
    );
    return () => window.clearTimeout(timer);
  }, [client, sessionId, requestId, told, writes]);
}

/** The language of a talk: that of the answer so far, else of the last one that has steps. */
export function useLanguage(sessionId: string, did: SchemaAnswerDid | null): Language {
  const client = useQueryClient();
  if (did) return did.language;
  const talk = client.getQueryData<SchemaSessionSnapshot>(keys.heinzel.session(sessionId));
  return talk?.messages?.findLast((message) => message.did)?.did?.language ?? "English";
}

/** Every call of one answer, the oldest first, and when hz began with it; `newest` changes when hz has more to tell. */
export function useCallsOf(
  sessionId: string,
  turnId: string,
  live: boolean,
  newest: string,
): UseQueryResult<{ began: string | null; calls: SchemaDoneCall[] }> {
  const read = useQuery({
    queryKey: keys.heinzel.done.turn(sessionId, turnId),
    queryFn: () =>
      unwrap(api.GET("/heinzel/done-calls", { params: { query: { session_id: sessionId, turn: turnId } } })),
    select: ({ answers = [] }) => ({
      began: answers[0]?.began ?? null,
      calls: answers.flatMap(({ calls }) => calls),
    }),
    // What was sent beside the answer goes on after it.
    refetchInterval: ({ state }) =>
      live || state.data?.answers?.some(({ calls }) => calls.some(({ status }) => status === "running"))
        ? LOOKS_MS
        : false,
    refetchOnMount: "always",
    retry: false,
    meta: HEARTBEAT,
  });
  const { refetch } = read;
  const seen = useRef(newest);
  useEffect(() => {
    if (seen.current === newest) return;
    seen.current = newest;
    void refetch();
  }, [newest, refetch]);
  return read;
}
