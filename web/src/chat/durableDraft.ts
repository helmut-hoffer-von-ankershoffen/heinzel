import { useCallback, useEffect, useRef, useState } from "react";
import { registerReloadHold, registerUpdatePreparation } from "@/features/runtime/updates/work";

const PREFIX = "hz.durable.composer.";
const REQUEST_ID = /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/;

export type DurableRequest = {
  request_id: string;
  message: string;
  accepted?: boolean;
  outcome?: "subscription_usage_limit";
  /** Why it got no answer, in one sentence, so that the line under it still says so after a reload. */
  reason?: string;
};

/** What hz accepts as one message; the composer itself takes less. */
const MAX_MESSAGE = 32_000;
export type DurableComposerState = {
  text: string;
  pending: DurableRequest | null;
  agentPending: DurableRequest | null;
  checkInRequest: string | null;
};

type SavedComposer = { version: 1; session_id: string } & DurableComposerState;
const empty = (): DurableComposerState => ({ text: "", pending: null, agentPending: null, checkInRequest: null });

function isRequest(value: unknown): value is DurableRequest {
  if (!value || typeof value !== "object") return false;
  const request = value as Partial<DurableRequest>;
  return (
    typeof request.request_id === "string" &&
    REQUEST_ID.test(request.request_id) &&
    typeof request.message === "string" &&
    request.message.length > 0 &&
    request.message.length <= MAX_MESSAGE &&
    (request.reason === undefined || typeof request.reason === "string") &&
    (request.accepted === undefined || typeof request.accepted === "boolean") &&
    (request.outcome === undefined || (request.outcome === "subscription_usage_limit" && request.accepted === true))
  );
}

function read(key: string, sessionId: string): { state: DurableComposerState; error: boolean } {
  try {
    const raw = sessionStorage.getItem(key);
    if (raw === null) return { state: empty(), error: false };
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== "object") return { state: empty(), error: true };
    const saved = value as Partial<SavedComposer>;
    if (
      saved.version !== 1 ||
      saved.session_id !== sessionId ||
      typeof saved.text !== "string" ||
      saved.text.length > 4000 ||
      (saved.pending !== null && !isRequest(saved.pending)) ||
      (saved.agentPending !== null && !isRequest(saved.agentPending)) ||
      (saved.checkInRequest !== null &&
        (typeof saved.checkInRequest !== "string" || !REQUEST_ID.test(saved.checkInRequest)))
    )
      return { state: empty(), error: true };
    return {
      state: {
        text: saved.text,
        pending: saved.pending ?? null,
        agentPending: saved.agentPending ?? null,
        checkInRequest: saved.checkInRequest ?? null,
      },
      error: false,
    };
  } catch {
    return { state: empty(), error: true };
  }
}

function hasWork(state: DurableComposerState): boolean {
  return Boolean(state.text || state.pending || state.agentPending || state.checkInRequest);
}

function write(key: string, sessionId: string, state: DurableComposerState): void {
  if (!hasWork(state)) {
    sessionStorage.removeItem(key);
    if (sessionStorage.getItem(key) !== null) throw new Error("The saved message could not be cleared.");
    return;
  }
  const value: SavedComposer = { version: 1, session_id: sessionId, ...state };
  const encoded = JSON.stringify(value);
  sessionStorage.setItem(key, encoded);
  if (sessionStorage.getItem(key) !== encoded) throw new Error("The message could not be preserved in this tab.");
}

const PREFILLED = "hz:durable-draft-prefilled";

/**
 * Put `text` in a Heinzel's composer without sending it ("Ask <Name>" on a card): after a draft already typed there,
 * never over a message on its way. False when the tab can't keep it or the saved draft is unreadable.
 */
export function prefillDurableDraft(sessionId: string, text: string): boolean {
  const key = `${PREFIX}${sessionId}`;
  const { state, error } = read(key, sessionId);
  if (error) return false;
  const joined = state.text.trim() ? `${state.text.trimEnd()}\n\n${text}` : text;
  try {
    write(key, sessionId, { ...state, text: joined.slice(0, 4000) });
  } catch {
    return false;
  }
  window.dispatchEvent(new CustomEvent(PREFILLED, { detail: sessionId }));
  return true;
}

/** How long a queued send waits for its chat to show the text before it lapses. */
const SEND_WINDOW_MS = 60_000;
/** Text a Shortcut or chat link asked to send at once (ADR 0170), per Heinzel, until its chat takes it. */
const sends = new Map<string, { text: string; until: number }>();
export const SEND_REQUESTED = "hz:durable-send-requested";

/**
 * Put `text` in a Heinzel's composer and ask its chat to send it at once (ADR 0170). Never over the person's work: with
 * a draft or a message on its way the text only joins the draft ("busy"); "failed" when the tab can't keep it.
 */
export function queueDurableSend(
  sessionId: string,
  text: string,
  now: () => number = Date.now,
): "queued" | "busy" | "failed" {
  const key = `${PREFIX}${sessionId}`;
  const { state, error } = read(key, sessionId);
  if (error) return "failed";
  if (hasWork(state)) return prefillDurableDraft(sessionId, text) ? "busy" : "failed";
  if (!prefillDurableDraft(sessionId, text)) return "failed";
  sends.set(sessionId, { text, until: now() + SEND_WINDOW_MS });
  window.dispatchEvent(new CustomEvent(SEND_REQUESTED, { detail: sessionId }));
  return "queued";
}

/** Whether the chat should send now: a queued send for this Heinzel whose text the composer shows; taken once. */
export function takeDurableSend(sessionId: string, shown: string, now: () => number = Date.now): boolean {
  const queued = sends.get(sessionId);
  if (!queued) return false;
  if (now() > queued.until) {
    sends.delete(sessionId);
    return false;
  }
  if (queued.text !== shown) return false;
  sends.delete(sessionId);
  return true;
}

/** Keep unsent and idempotently retryable work in this tab, scoped to one durable session. */
export function useDurableDraft(sessionId: string) {
  const key = `${PREFIX}${sessionId}`;
  const [initial] = useState(() => read(key, sessionId));
  const [state, setState] = useState(initial.state);
  const stateRef = useRef(state);
  const [storageError, setStorageError] = useState(initial.error);
  const [recoveryBlocked, setRecoveryBlocked] = useState(initial.error);
  // The person can't edit the composer for a lasting reason (a retired Heinzel, a chat that didn't load): its text
  // no longer holds the reload; the update preparation still saves it.
  const locked = useRef(false);
  const setLocked = useCallback((value: boolean) => {
    locked.current = value;
  }, []);

  const update = useCallback(
    (patch: Partial<DurableComposerState>): boolean => {
      if (recoveryBlocked) return false;
      const next = { ...stateRef.current, ...patch };
      stateRef.current = next;
      setState(next);
      try {
        write(key, sessionId, next);
        setStorageError(false);
        return true;
      } catch {
        setStorageError(true);
        return false;
      }
    },
    [key, recoveryBlocked, sessionId],
  );

  const resolveRecovery = useCallback((): boolean => {
    try {
      sessionStorage.removeItem(key);
      if (sessionStorage.getItem(key) !== null) return false;
      const next = empty();
      stateRef.current = next;
      setState(next);
      setStorageError(false);
      setRecoveryBlocked(false);
      return true;
    } catch {
      setStorageError(true);
      return false;
    }
  }, [key]);

  // A card's "Ask <Name>" prefilled this composer while it is shown: take the text it saved.
  useEffect(() => {
    const prefilled = (event: Event) => {
      if ((event as CustomEvent<string>).detail !== sessionId || recoveryBlocked) return;
      const { state: saved, error } = read(key, sessionId);
      if (error) return;
      stateRef.current = saved;
      setState(saved);
    };
    window.addEventListener(PREFILLED, prefilled);
    return () => window.removeEventListener(PREFILLED, prefilled);
  }, [key, recoveryBlocked, sessionId]);

  useEffect(
    () =>
      registerUpdatePreparation(() => {
        if (recoveryBlocked || storageError)
          throw new Error("The durable message could not be preserved; resolve it before updating.");
        write(key, sessionId, stateRef.current);
      }),
    [key, recoveryBlocked, sessionId, storageError],
  );

  // Unsent text the person can still edit, or a message still on its way, holds off the reload an automatic update needs.
  useEffect(
    () =>
      registerReloadHold(() => {
        const current = stateRef.current;
        return (
          (!locked.current && current.text.trim() !== "") || current.pending !== null || current.agentPending !== null
        );
      }),
    [],
  );

  return { state, update, storageError, recoveryBlocked, resolveRecovery, setLocked };
}
