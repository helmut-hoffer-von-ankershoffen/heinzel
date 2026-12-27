// Stopping an answer: the button in the place of Send, and Escape. hz ends the turn wherever it runs, in this window's
// request, another window's or the terminal's, and hands back what it had said as its answer. A Stop counts from the
// moment of the press on Send: until hz has the message, it is held here and goes out right behind it.
import { type RefObject, useEffect, useRef, useState } from "react";
import { api, authorityMiddleware, problem } from "@/api/client";
import type { SchemaSessionMessage } from "@/api/schema";
import { fetchTurnState, useTurnAction } from "@/chat/UncertainTurnRecovery";
import { usePaneFocus } from "@/lib/paneFocus";

/** How often a stopped turn is looked at until it has ended. */
const LOOK_MS = 500;

export type Stopping = {
  /** The person pressed Stop; the end of the answer is about to come. */
  stopping: boolean;
  /** hz did not hear it: the person may press again. */
  failed: boolean;
  /** What has begun and ends first, in the operation's own words: a change is never cut off in the middle. */
  finishing: string;
  stop: () => void;
};

type Asked = { id: string; heard: boolean | null; finishing: string };

/** So long a run may take before a Stop is offered for it. */
const LONG_MS = 10_000;

/** Whether the run `id`, which began then by this window's clock, has taken long. */
export function useLong(id: string | undefined, began: number): boolean {
  const [long, setLong] = useState<string>();
  useEffect(() => {
    if (id === undefined) return;
    const timer = window.setTimeout(() => setLong(id), Math.max(0, began + LONG_MS - Date.now()));
    return () => window.clearTimeout(timer);
  }, [id, began]);
  return id !== undefined && (long === id || Date.now() - began >= LONG_MS);
}

/** The message whose answer runs now. `accepted`: hz has it, so it can be stopped there. */
export type Running = { id: string; accepted: boolean };

/**
 * `running`: null while no answer comes. `pane`: where Escape belongs, by the one rule for the whole app: every open
 * pane, menu or dialog goes first, whenever it opened, and the answer last. `onEnded`: the answer as it ended, or null
 * when it is there to be read, although nobody told this window.
 */
export function useStopTurn(
  sessionId: string,
  running: Running | null,
  pane: RefObject<HTMLElement | null>,
  onEnded: (id: string, answer: SchemaSessionMessage | null) => void,
): Stopping {
  const id = running?.id ?? null;
  const begin = useTurnAction(sessionId, id ?? "");
  const [asked, setAsked] = useState<Asked | null>(null);
  const mine = id !== null && asked?.id === id ? asked : null;
  const stopping = mine !== null && mine.heard !== false;
  const stop = () => {
    if (id !== null && !stopping) setAsked({ id, heard: null, finishing: "" });
  };
  const ended = useRef(onEnded);
  ended.current = onEnded;
  const goes = mine?.heard === null && running?.accepted === true;
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each press, as soon as hz has the message
  useEffect(() => {
    if (!goes || id === null) return;
    const action = begin();
    void (async () => {
      try {
        const { data, error, response } = await api.POST("/heinzel/stop-chat-turn", {
          middleware: authorityMiddleware(action.authority),
          signal: action.signal,
          body: { session_id: sessionId, request_id: id },
        });
        if (!response.ok || !data) throw problem(response.status, error);
        if (!action.current()) return;
        if (data.answer) ended.current(id, data.answer);
        else setAsked({ id, heard: true, finishing: data.finishing?.at(-1) ?? "" });
      } catch {
        if (action.current()) setAsked({ id, heard: false, finishing: "" });
      } finally {
        action.finish();
      }
    })();
  }, [goes, id]);
  // Nothing runs any more. The same message may be tried again, and this Stop said nothing about that.
  useEffect(() => {
    if (id === null) setAsked(null);
  }, [id]);
  const heard = mine?.heard === true;
  useEffect(() => {
    if (!heard || id === null) return;
    const controller = new AbortController();
    let timer = 0;
    const look = async () => {
      try {
        const state = await fetchTurnState(sessionId, id, undefined, controller.signal);
        if (state.status === "completed" || state.status === "abandoned") return ended.current(id, null);
      } catch {
        // hz answers again in a moment, or the request that waits for the answer says what is wrong.
      }
      if (!controller.signal.aborted) timer = window.setTimeout(() => void look(), LOOK_MS);
    };
    timer = window.setTimeout(() => void look(), LOOK_MS);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [heard, id, sessionId]);
  usePaneFocus({ open: id !== null, pane, onClose: stop, into: "none", last: true });
  return { stopping, failed: mine?.heard === false, finishing: mine?.finishing ?? "", stop };
}
