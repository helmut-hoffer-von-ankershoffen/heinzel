// What happens to a message that got no answer: it is tried again or left, and the chat goes on either way.
// A turn that started is never run again, since it may have done something already: it is set aside first, and the
// person's words go out as a new message. A turn that still runs can be neither; the server says so and the chat waits.
import { ApiError, api, authorityMiddleware, problem } from "@/api/client";
import { fetchTurnState } from "@/chat/UncertainTurnRecovery";
import { t } from "@/i18n";
import { unreachableError } from "@/splash/store";

/** How a turn stands once someone asked to end it: `unsent` means that hz never got the message. */
export type Ended = "left" | "answered" | "running" | "unsent";
type Scope = { authority: number; signal: AbortSignal };

/** The server refuses to speak of this message at all. */
const unknownMessage = (reason: unknown) => reason instanceof ApiError && [400, 404].includes(reason.status);

/**
 * Sets a turn aside for good, whatever its state. The state is read first and, if the answer to the request gets lost,
 * once more after it: what the server has recorded decides, never what this tab believes. `acknowledged`: hz confirmed
 * once that it has the message. A server that does not know it then has a problem of its own, which is said; only a
 * message that was never confirmed may turn out never to have arrived.
 */
export async function leaveTurn(
  sessionId: string,
  requestId: string,
  acknowledged: boolean,
  scope: Scope,
): Promise<Ended> {
  let state: Awaited<ReturnType<typeof fetchTurnState>>;
  try {
    state = await fetchTurnState(sessionId, requestId, scope.authority, scope.signal);
  } catch (reason) {
    if (!acknowledged && unknownMessage(reason)) return "unsent";
    throw reason;
  }
  const known = settled(state);
  if (known) return known;
  try {
    const { data, error, response } = await api.POST("/heinzel/abandon-chat-turn", {
      middleware: authorityMiddleware(scope.authority),
      signal: scope.signal,
      body: {
        session_id: sessionId,
        request_id: requestId,
        acknowledge_uncertain: true,
        expected_status: state.status === "pending" ? "pending" : "unresolved",
      },
    });
    if (!response.ok || !data) throw problem(response.status, error);
    if (data.session_id !== sessionId || data.request_id !== requestId || data.status !== "abandoned")
      throw new Error("Unexpected resolution");
    return "left";
  } catch (reason) {
    const now = settled(await fetchTurnState(sessionId, requestId, scope.authority, scope.signal));
    if (now) return now;
    throw reason;
  }
}

function settled(state: { status: string; running?: boolean }): Ended | null {
  if (state.status === "completed") return "answered";
  if (state.status === "abandoned") return "left";
  return state.status === "unresolved" && state.running ? "running" : null;
}

const SHORT = 160;

/** Why something failed, in one short sentence: the server's own first one, or that hz did not answer at all. */
export function reasonOf(reason: unknown): string | undefined {
  if (unreachableError(reason)) return t("oneChat.unreachable");
  if (!(reason instanceof ApiError)) return undefined;
  if (reason.code === "subscription_usage_limit") return t("oneChat.limit");
  return inShort(reason.message);
}

/** The first sentence of a reason, as it stands under a message. */
export function inShort(why: string): string | undefined {
  const text = why.replace(/\s+/g, " ").trim();
  const first = text.length > SHORT ? (/^.{20,}?[.!?](?=\s)/.exec(text)?.[0] ?? text) : text;
  const short = first.length > SHORT ? `${first.slice(0, SHORT - 1).trimEnd()}…` : first;
  return short && !/[.!?…]$/.test(short) ? `${short}.` : short || undefined;
}

/** Whether the cause is the sign-in to the AI, which is mended in Settings. */
export const aboutAccess = (reason: string | undefined): boolean =>
  /(?:ai access|authentication|unauthorized|credentials|login|sign.in|api key|subscription)/i.test(reason ?? "");
