// Gives one message to hz and says what came of it. Whether it may go is decided before (`outbox.ts`).
import type { Middleware } from "openapi-fetch";
import { ApiError, api } from "@/api/client";
import { authorityEpoch } from "@/api/token";
import { thingIds } from "@/chat/add/things";
import { leaveTurn, reasonOf } from "@/chat/failedTurn";
import { type DurableRequest, takesOff } from "@/chat/keptMessages";
import { result } from "@/chat/sessionQuery";
import { isAway, isKept } from "@/chat/there/readThere";
import { fetchTurnState } from "@/chat/UncertainTurnRecovery";

/** Words go to hz only under the sign-in they were written under, however long they waited on the way. */
export const sameSignIn = (authority: number): Middleware[] => [
  {
    onRequest({ request }) {
      if (authorityEpoch() !== authority) throw new Error("Browser authority changed");
      return request;
    },
  },
];

/** What a server on the way says when it did not hear hz: hz may have the message all the same. */
const ON_THE_WAY = [408, 502, 504];
/** Whether hz may have a message though its taking went wrong. Only hz's own no is a no. */
export const mayHaveIt = (reason: unknown): boolean =>
  !(reason instanceof ApiError) || ON_THE_WAY.includes(reason.status) || isAway(reason);

export type Came =
  | { what: "taken"; seq?: number }
  /** It waits in this hz for the other computer its Heinzel lives on. */
  | { what: "kept" }
  | { what: "lost" }
  | { what: "refused"; reason: string };

/** `request` as it is kept: `steers` belongs to what hz knows it by, so another try has it as the first one had. */
export async function handOver(sessionId: string, request: DurableRequest, authority: number): Promise<Came> {
  const { request_id, message, things, place_first, pointed, steers } = request;
  const lands = takesOff(request_id);
  try {
    const taken = await result(
      api.POST("/heinzel/chat", {
        middleware: sameSignIn(authority),
        body: {
          ...{ request_id, message, session_id: sessionId, when_busy: steers ? "steer" : "follow_up" },
          ...thingIds(things),
          ...(place_first ? { place_first } : {}),
          ...(pointed?.length ? { pointed } : {}),
        },
      }),
    );
    return { what: "taken", seq: taken.inbox_position };
  } catch (reason) {
    if (isKept(reason)) return { what: "kept" };
    if (mayHaveIt(reason)) return { what: "lost" };
    // Another window may have given it to hz in other terms: then hz has it, and nothing was refused.
    if (reason instanceof ApiError && reason.status === 400 && (await isKnown(sessionId, request_id, authority)))
      return { what: "taken" };
    return { what: "refused", reason: reasonOf(reason) ?? "" };
  } finally {
    lands();
  }
}

const isKnown = (sessionId: string, id: string, authority: number): Promise<boolean> =>
  fetchTurnState(sessionId, id, authority).then(
    () => true,
    () => false,
  );

/** It was taken back while it was on its way: hz sets it aside unanswered. */
export async function takenBack(sessionId: string, id: string, authority: number): Promise<void> {
  try {
    await leaveTurn(sessionId, id, false, { authority, signal: new AbortController().signal });
  } catch {
    // It stands in the conversation then, where the person can leave it.
  }
}
