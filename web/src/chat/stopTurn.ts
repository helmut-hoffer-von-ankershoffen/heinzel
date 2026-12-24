// Stopping an answer that is being written: the button in the place of Send, and Escape. hz ends the turn wherever it
// runs, in this window's request, another window's or the terminal's, and records what it has done as its answer.
import { type RefObject, useEffect, useRef, useState } from "react";
import { api, authorityMiddleware, problem } from "@/api/client";
import { fetchTurnState, useTurnAction } from "@/chat/UncertainTurnRecovery";
import { usePaneFocus } from "@/lib/paneFocus";

/** How often a stopped turn is looked at until it has ended. */
const LOOK_MS = 500;

export type Stopping = {
  /** hz knows that it should stop; its answer is about to come. */
  stopping: boolean;
  /** hz did not hear it: the person may press again. */
  failed: boolean;
  stop: () => void;
};

/**
 * `requestId`: the message whose answer runs now, or null while none does. `pane`: where Escape belongs, by the one
 * rule for the whole app: every open pane, menu or dialog goes first, whenever it opened, and the answer last.
 * `onEnded`: the answer is there to be read, although nobody told this window.
 */
export function useStopTurn(
  sessionId: string,
  requestId: string | null,
  pane: RefObject<HTMLElement | null>,
  onEnded: () => void,
): Stopping {
  const begin = useTurnAction(sessionId, requestId ?? "");
  const [asked, setAsked] = useState<{ id: string; heard: boolean | null } | null>(null);
  const mine = requestId !== null && asked?.id === requestId ? asked : null;
  const stopping = mine !== null && mine.heard !== false;
  const stop = () => {
    if (requestId === null || stopping) return;
    setAsked({ id: requestId, heard: null });
    const action = begin();
    void (async () => {
      try {
        const { data, error, response } = await api.POST("/heinzel/stop-chat-turn", {
          middleware: authorityMiddleware(action.authority),
          signal: action.signal,
          body: { session_id: sessionId, request_id: requestId },
        });
        if (!response.ok || !data) throw problem(response.status, error);
        if (action.current()) setAsked({ id: requestId, heard: true });
      } catch {
        if (action.current()) setAsked({ id: requestId, heard: false });
      } finally {
        action.finish();
      }
    })();
  };
  // Nothing runs any more. The same message may be tried again, and this Stop said nothing about that.
  useEffect(() => {
    if (requestId === null) setAsked(null);
  }, [requestId]);
  const ended = useRef(onEnded);
  ended.current = onEnded;
  useEffect(() => {
    if (!stopping || requestId === null) return;
    const controller = new AbortController();
    let timer = 0;
    const look = async () => {
      try {
        const state = await fetchTurnState(sessionId, requestId, undefined, controller.signal);
        if (state.status === "completed" || state.status === "abandoned") return ended.current();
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
  }, [stopping, requestId, sessionId]);
  usePaneFocus({ open: requestId !== null, pane, onClose: stop, into: "none", last: true });
  return { stopping, failed: mine?.heard === false, stop };
}
