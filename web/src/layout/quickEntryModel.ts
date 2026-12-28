// The menu bar quick entry's rules, shared with the Mac app's native one (apple/App/MenuBarQuickEntryModel.swift):
// which Heinzel it addresses first, what its keys do, and the states a send goes through.
import { token } from "@/api/token";

export type QuickEntryCandidate = {
  session_id: string;
  name: string;
  state: string;
  last_approved_at?: string | null;
};

/**
 * The Heinzel this device last sent to, while it is still listed and not retired; otherwise the one most recently
 * approved; otherwise the first listed. Null only when there is none to address.
 */
export function defaultRecipient(roster: readonly QuickEntryCandidate[], remembered: string | null): string | null {
  const candidates = roster.filter((item) => item.state !== "retired");
  if (remembered && candidates.some((item) => item.session_id === remembered)) return remembered;
  let latest: { id: string; at: number } | null = null;
  for (const item of candidates) {
    const at = item.last_approved_at ? Date.parse(item.last_approved_at) : Number.NaN;
    // Strictly newer only, so a tie keeps the roster's order.
    if (Number.isFinite(at) && (latest === null || at > latest.at)) latest = { id: item.session_id, at };
  }
  return latest?.id ?? candidates[0]?.session_id ?? null;
}

const RECENT_KEY = "hz.quickEntry.recent";

/** The last Heinzel this device's quick entry delivered to, for this workspace (its origin's storage). */
export function rememberedRecipient(storage: Pick<Storage, "getItem"> = localStorage): string | null {
  try {
    return storage.getItem(RECENT_KEY);
  } catch {
    return null;
  }
}

export function rememberRecipient(id: string, storage: Pick<Storage, "setItem"> = localStorage): void {
  try {
    storage.setItem(RECENT_KEY, id);
  } catch {
    // Private mode or a full store: the default falls back to the most recently approved Heinzel.
  }
}

export type KeyAction = "send" | "newline" | "close" | "ignore";

/** Return sends, Shift-Return adds a line, Escape closes; an input method's composition keeps its own keys. */
export function keyAction(event: {
  key: string;
  shiftKey: boolean;
  altKey: boolean;
  metaKey: boolean;
  ctrlKey: boolean;
  isComposing?: boolean;
}): KeyAction {
  if (event.isComposing) return "ignore";
  if (event.key === "Escape") return "close";
  if (event.key !== "Enter") return "ignore";
  const other = event.altKey || event.metaKey || event.ctrlKey;
  if (other) return "ignore";
  return event.shiftKey ? "newline" : "send";
}

export type SendOutcome = "replied" | "working" | "unavailable" | "sign-in" | "unconfirmed" | "rejected";

export type QuickEntryState =
  | { kind: "composing" }
  | { kind: "sending" }
  | { kind: "sent" }
  | { kind: "working" }
  | { kind: "replied" }
  | { kind: "failed"; message: string };

/** What the entry says after a send, from whether the inbox took it and how the reply ended. */
export function settle(outcome: SendOutcome, delivered: boolean): QuickEntryState {
  if (outcome === "replied" || outcome === "working") return { kind: outcome };
  if (delivered) return { kind: "sent" };
  const message = {
    unavailable: "The workspace isn’t ready. Try again.",
    "sign-in": "Sign in to the workspace, then try again.",
    unconfirmed: "Delivery wasn’t confirmed. Try again; it won’t be sent twice.",
    rejected: "The host rejected this message. Check the Heinzel and the text.",
  }[outcome];
  return { kind: "failed", message };
}

const post = (path: string, body: unknown, signal?: AbortSignal) =>
  fetch(
    new Request(new URL(path, window.location.origin), {
      method: "POST",
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      signal,
      headers: { Authorization: `Bearer ${token() ?? ""}`, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  );

const get = (path: string, query: Record<string, string>) =>
  fetch(
    new Request(new URL(`${path}?${new URLSearchParams(query)}`, window.location.origin), {
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      signal: AbortSignal.timeout(15_000),
      headers: { Authorization: `Bearer ${token() ?? ""}` },
    }),
  );

/** How long the entry waits for the reply; an answer may take longer, and hz works on it either way. */
const WAIT_MS = 300_000;

/** The reply did not come while the entry waited: hz says whether it is still being worked on. */
async function howItStands(sessionId: string, requestId: string, lookImpl: typeof get): Promise<SendOutcome> {
  try {
    const looked = await lookImpl("/api/heinzel/chat-turn-state", { session_id: sessionId, request_id: requestId });
    if (!looked.ok) return "unconfirmed";
    const state = (await looked.json()) as { request_id?: string; status?: string; running?: boolean };
    if (state.request_id !== requestId) return "unconfirmed";
    if (state.status === "completed") return "replied";
    return state.running === true ? "working" : "unconfirmed";
  } catch {
    return "unconfirmed";
  }
}

/**
 * Write the message to the Heinzel's inbox, report that, then wait for the reply. The same request id makes a retry
 * safe: the host never takes it twice. The host finishes the turn even if this page goes away meanwhile.
 */
export async function sendQuickEntry({
  sessionId,
  requestId,
  text,
  about,
  onDelivered,
  fetchImpl = post,
  lookImpl = get,
}: {
  sessionId: string;
  requestId: string;
  text: string;
  /** The card with the waiting text the message is about, by hz's own number. */
  about?: string;
  onDelivered: () => void;
  fetchImpl?: typeof post;
  lookImpl?: typeof get;
}): Promise<SendOutcome> {
  if (!token()) return "sign-in";
  try {
    const accepted = await fetchImpl(
      "/api/heinzel/chat",
      { session_id: sessionId, request_id: requestId, message: text, when_busy: "follow_up", ...(about && { about }) },
      AbortSignal.timeout(15_000),
    );
    if (accepted.status === 401 || accepted.status === 403) return "sign-in";
    if (accepted.status === 404 || accepted.status === 422) return "rejected";
    if (!accepted.ok) return "unconfirmed";
    const inbox = (await accepted.json()) as {
      session_id?: string;
      request_id?: string;
      disposition?: string;
      inbox_position?: number;
    };
    if (
      inbox.session_id !== sessionId ||
      inbox.request_id !== requestId ||
      !["started", "queued", "steered"].includes(inbox.disposition ?? "") ||
      !Number.isInteger(inbox.inbox_position) ||
      (inbox.inbox_position ?? 0) <= 0
    )
      return "unconfirmed";
  } catch {
    return "unconfirmed";
  }
  onDelivered();
  try {
    const reply = await fetchImpl(
      "/api/heinzel/answer-chat",
      { session_id: sessionId, request_id: requestId },
      AbortSignal.timeout(WAIT_MS),
    );
    if (!reply.ok) return "unconfirmed";
    const answer = (await reply.json()) as { session_id?: string; request_id?: string; message?: { role?: string } };
    return answer.session_id === sessionId && answer.request_id === requestId && answer.message?.role === "assistant"
      ? "replied"
      : "unconfirmed";
  } catch {
    return howItStands(sessionId, requestId, lookImpl);
  }
}
