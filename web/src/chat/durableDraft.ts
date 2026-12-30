import { useCallback, useEffect, useRef, useState } from "react";
import type { SchemaPointed } from "@/api/client";
import { token } from "@/api/token";
import { areThings } from "@/chat/add/things";
import type { Thing } from "@/chat/add/types";
import { arePointed, areSigns, moved, type Sign, signsOf, standing } from "@/chat/at/signs";
import { registerReloadHold, registerUpdatePreparation } from "@/features/runtime/updates/work";
import { DRAFT_KEPT_MS, expireDrafts, keptOnDisk, DRAFT_PREFIX as PREFIX, writingStopped } from "@/lib/keptDrafts";

/** In the Mac app on its own workspace a draft outlives the app (a day); where the page can't tell, it stays in the tab. */
const store = (): Storage => (keptOnDisk() ? localStorage : sessionStorage);

/** An older version kept it in the tab: take that over once, so that the update that brings this loses nothing. */
function takeOverTab(key: string): void {
  if (store() === sessionStorage) return;
  try {
    const old = sessionStorage.getItem(key);
    if (old === null || localStorage.getItem(key) !== null) return;
    const saved = JSON.parse(old) as object;
    localStorage.setItem(key, JSON.stringify({ ...saved, saved_at: Date.now() }));
    sessionStorage.removeItem(key);
  } catch {
    // Unreadable: the chat says so when it reads it.
  }
}
const REQUEST_ID = /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/;

export type DurableRequest = {
  request_id: string;
  message: string;
  /** The photos, files and folders that go with it; with one of them it may be without words. */
  things?: Thing[];
  /** The connector the person picked for it (`place` of the list): the Heinzel looks there first. */
  place_first?: string;
  /** What its words point at with an "@", and where each stands. */
  pointed?: SchemaPointed[];
  /** When it was sent, by this window's clock. Its words left the composer then; an older version kept them there too. */
  at?: string;
  accepted?: boolean;
  /** Sent while an answer was on its way: hz knows it as such, and only the same request is the same message. */
  steers?: boolean;
  /** Nobody had read it when the person pressed Stop; false once they said that it goes out. */
  held?: boolean;
  /** hz did not take it, and the person has not said yet what becomes of it. */
  refused?: boolean;
  outcome?: "subscription_usage_limit";
  /** Why it got no answer, in one sentence, so that the line under it still says so after a reload. */
  reason?: string;
};

/** What the person types is at most this, as much as hz takes as one message; what is put together from several texts
 *  may be longer and is never cut. */
export const COMPOSER_LENGTH = 32_000;
/** The longest text kept in this tab: twice what hz accepts as one message, so that joining two never loses one. */
const MAX_KEPT = 64_000;
export type DurableComposerState = {
  text: string;
  /** The chosen things in `text`; none is the same as an empty list. */
  signs?: Sign[];
  pending: DurableRequest | null;
  agentPending: DurableRequest | null;
  checkInRequest: string | null;
  /** Words sent while an answer was on its way, until hz said that they were heard or answered; mostly absent. */
  meanwhile?: DurableRequest[];
  /** Sent, and hz has not been given it yet (`outbox.ts`); mostly absent. */
  outbox?: DurableRequest[];
};

type SavedComposer = { version: 1; session_id: string; saved_at?: number } & DurableComposerState;
const empty = (): DurableComposerState => ({ text: "", pending: null, agentPending: null, checkInRequest: null });

function isRequest(value: unknown): value is DurableRequest {
  if (!value || typeof value !== "object") return false;
  const request = value as Partial<DurableRequest>;
  return (
    typeof request.request_id === "string" &&
    REQUEST_ID.test(request.request_id) &&
    typeof request.message === "string" &&
    (request.things === undefined || areThings(request.things)) &&
    (request.pointed === undefined || arePointed(request.pointed)) &&
    (request.place_first === undefined || typeof request.place_first === "string") &&
    (request.message.length > 0 || Boolean(request.things?.length)) &&
    request.message.length <= MAX_KEPT &&
    (request.reason === undefined || typeof request.reason === "string") &&
    (request.at === undefined || (typeof request.at === "string" && !Number.isNaN(Date.parse(request.at)))) &&
    (request.accepted === undefined || typeof request.accepted === "boolean") &&
    (request.steers === undefined || typeof request.steers === "boolean") &&
    (request.outcome === undefined || (request.outcome === "subscription_usage_limit" && request.accepted === true))
  );
}

const areRequests = (value: unknown): boolean =>
  value === undefined || (Array.isArray(value) && value.every(isRequest));

/** What only the window that sent it takes to hz. */
type Sent = Pick<DurableComposerState, "pending" | "meanwhile" | "outbox">;
/**
 * Two windows on one chat share the kept text, and each writes over what the other kept. So a window also keeps what
 * itself has sent in its own tab, where a reload finds it.
 */
const ownKey = (key: string) => `${key}.sent`;
function readOwn(key: string): Sent | null {
  if (store() === sessionStorage) return null;
  try {
    const { saved_at, pending, meanwhile, outbox } = JSON.parse(sessionStorage.getItem(ownKey(key)) ?? "null") ?? {};
    if (typeof saved_at !== "number" || Date.now() - saved_at > DRAFT_KEPT_MS) return null;
    if ((pending !== null && !isRequest(pending)) || !areRequests(meanwhile) || !areRequests(outbox)) return null;
    return { pending, meanwhile, outbox };
  } catch {
    return null; // the shared one is all there is
  }
}
function writeOwn(key: string, { pending, meanwhile, outbox }: DurableComposerState): void {
  if (store() === sessionStorage) return;
  const any = pending || meanwhile?.length || outbox?.length;
  if (any) sessionStorage.setItem(ownKey(key), JSON.stringify({ saved_at: Date.now(), pending, meanwhile, outbox }));
  else sessionStorage.removeItem(ownKey(key));
}

function read(key: string, sessionId: string): { state: DurableComposerState; error: boolean } {
  try {
    takeOverTab(key);
    const raw = store().getItem(key);
    const own = readOwn(key);
    if (raw === null) return { state: { ...empty(), ...own }, error: false };
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== "object") return { state: empty(), error: true };
    const saved = value as Partial<SavedComposer>;
    if (store() === localStorage && typeof saved.saved_at === "number" && Date.now() - saved.saved_at > DRAFT_KEPT_MS) {
      store().removeItem(key); // a day old: let it go
      return { state: empty(), error: false };
    }
    if (
      saved.version !== 1 ||
      saved.session_id !== sessionId ||
      typeof saved.text !== "string" ||
      saved.text.length > MAX_KEPT ||
      (saved.pending !== null && !isRequest(saved.pending)) ||
      (saved.agentPending !== null && !isRequest(saved.agentPending)) ||
      (saved.checkInRequest !== null &&
        (typeof saved.checkInRequest !== "string" || !REQUEST_ID.test(saved.checkInRequest))) ||
      !areRequests(saved.meanwhile) ||
      !areRequests(saved.outbox)
    )
      return { state: empty(), error: true };
    return {
      state: {
        text: saved.text,
        ...(areSigns(saved.signs) ? { signs: standing(saved.text, saved.signs) } : {}),
        pending: saved.pending ?? null,
        agentPending: saved.agentPending ?? null,
        checkInRequest: saved.checkInRequest ?? null,
        ...(saved.meanwhile?.length ? { meanwhile: saved.meanwhile } : {}),
        ...(saved.outbox?.length ? { outbox: saved.outbox } : {}),
        ...own,
      },
      error: false,
    };
  } catch {
    return { state: empty(), error: true };
  }
}

function hasWork(state: DurableComposerState): boolean {
  return Boolean(
    state.text ||
      state.pending ||
      state.agentPending ||
      state.checkInRequest ||
      state.meanwhile?.length ||
      state.outbox?.length,
  );
}

function write(key: string, sessionId: string, state: DurableComposerState): void {
  if (!hasWork(state)) {
    writeOwn(key, state);
    store().removeItem(key);
    if (store().getItem(key) !== null) throw new Error("The saved message could not be cleared.");
    return;
  }
  // Signed out: nothing of it goes back to disk, until the app puts a new session into the page.
  if (store() === localStorage && writingStopped() && token() === null) return;
  const value: SavedComposer = { version: 1, session_id: sessionId, saved_at: Date.now(), ...state };
  const encoded = JSON.stringify(value);
  writeOwn(key, state);
  store().setItem(key, encoded);
  if (store().getItem(key) !== encoded) throw new Error("The message could not be preserved in this tab.");
}

const PREFILLED = "hz:durable-draft-prefilled";

const BETWEEN = "\n\n";
/** `draft` with `text` under it; nothing of either is lost. */
const joined = (draft: string, text: string): string => (draft.trim() ? `${draft.trimEnd()}${BETWEEN}${text}` : text);

/** A message hz never got goes back into the composer: above what stands there, unless it still stands there itself. */
export const withWords = (draft: string, message: string): string =>
  draft === message || draft.startsWith(message.trimEnd() + BETWEEN)
    ? draft
    : draft.trim()
      ? joined(message, draft)
      : message;

/** The draft with a message hz never got in it again, and what both point at. */
export function givenBack(now: DurableComposerState, pending: DurableRequest): Partial<DurableComposerState> {
  const text = withWords(now.text, pending.message);
  const signs = text === now.text ? (now.signs ?? []) : moved(now.text, text, now.signs ?? []);
  const had = signsOf(pending.message, pending.pointed);
  return { pending: null, text, signs: standing(text, [...had, ...signs]) };
}

/** The draft once `message` has left it: what was added under it meanwhile stays, as does a draft of its own. */
export function withoutWords(draft: string, message: string): string {
  const sent = message.trimEnd() + BETWEEN;
  return draft === message ? "" : draft.startsWith(sent) ? draft.slice(sent.length) : draft;
}

/** What the person is writing beside a message that is on its way, or that did not go through. */
export const besideMessage = ({ text, pending }: Pick<DurableComposerState, "text" | "pending">): string =>
  pending && !pending.at ? withoutWords(text, pending.message) : text;

/**
 * Put `text` in a Heinzel's composer without sending it ("Ask <Name>" on a card): after a draft already typed there,
 * never over a message on its way. False when the tab can't keep it or the saved draft is unreadable.
 */
export function prefillDurableDraft(sessionId: string, text: string): boolean {
  const key = `${PREFIX}${sessionId}`;
  const { state, error } = read(key, sessionId);
  if (error) return false;
  try {
    write(key, sessionId, { ...state, text: joined(state.text, text) });
  } catch {
    return false;
  }
  window.dispatchEvent(new CustomEvent(PREFILLED, { detail: sessionId }));
  return true;
}

/** How long a queued send waits for its chat to show the text before it lapses. */
const SEND_WINDOW_MS = 60_000;
/** Whose words a queued text is: the person typed it into a box of the app, or a Shortcut or a chat link brought it. */
export type SendFrom = "typed" | "link";
/** A fresh id for words that go out again: what a link or a device brought stays brought (`passed_on` in hz). */
export const anewId = (id: string | undefined) =>
  `${/^(?:link|share)-/.test(id ?? "") ? "link-" : ""}${crypto.randomUUID()}`;
/** Text to send at once (ADR 0170), per Heinzel, until its chat takes it. */
const sends = new Map<string, { text: string; from: SendFrom; at: string; until: number }>();
export const SEND_REQUESTED = "hz:durable-send-requested";

/**
 * Put `text` in a Heinzel's composer and ask its chat to send it at once (ADR 0170). Never over the person's work: with
 * a draft or a message on its way the text only joins the draft ("busy"); "failed" when the tab can't keep it.
 * `from`: hz counts a text nobody typed as somebody else's words (ADR 0198), so whoever hands it over says which it is.
 */
export function queueDurableSend(
  sessionId: string,
  text: string,
  from: SendFrom,
  now: () => number = Date.now,
): "queued" | "busy" | "failed" {
  const key = `${PREFIX}${sessionId}`;
  const { state, error } = read(key, sessionId);
  if (error) return "failed";
  if (hasWork(state)) return prefillDurableDraft(sessionId, text) ? "busy" : "failed";
  if (!prefillDurableDraft(sessionId, text)) return "failed";
  sends.set(sessionId, { text, from, at: new Date(now()).toISOString(), until: now() + SEND_WINDOW_MS });
  window.dispatchEvent(new CustomEvent(SEND_REQUESTED, { detail: sessionId }));
  return "queued";
}

/** The message its chat is about to send, so that it stands there before the chat itself was read; it stays queued. */
export function queuedDurableSend(
  sessionId: string,
  shown: string,
  now: () => number = Date.now,
): { message: string; at: string } | null {
  const queued = sends.get(sessionId);
  return queued && queued.text === shown && now() <= queued.until ? { message: queued.text, at: queued.at } : null;
}

/** Whose text the chat should send now, or null: one queued for this Heinzel that the composer shows; taken once. */
export function takeDurableSend(sessionId: string, shown: string, now: () => number = Date.now): SendFrom | null {
  const queued = sends.get(sessionId);
  if (!queued) return null;
  if (now() > queued.until) {
    sends.delete(sessionId);
    return null;
  }
  if (queued.text !== shown) return null;
  sends.delete(sessionId);
  return queued.from;
}

/** Keep unsent and idempotently retryable work in this tab, scoped to one durable session. */
export function useDurableDraft(sessionId: string) {
  const key = `${PREFIX}${sessionId}`;
  const [initial] = useState(() => {
    expireDrafts();
    return read(key, sessionId);
  });
  const [state, setState] = useState(initial.state);
  const stateRef = useRef(state);
  // Counts what was put into the composer from elsewhere while it was shown, so that the cursor can follow it.
  const [added, setAdded] = useState(0);
  const [storageError, setStorageError] = useState(initial.error);
  const [recoveryBlocked, setRecoveryBlocked] = useState(initial.error);
  // The person can't edit the composer for a lasting reason (a retired Heinzel, a chat that didn't load): its text
  // no longer holds the reload; the update preparation still saves it.
  const locked = useRef(false);
  const setLocked = useCallback((value: boolean) => {
    locked.current = value;
  }, []);

  const update = useCallback(
    (change: Partial<DurableComposerState> | ((now: DurableComposerState) => Partial<DurableComposerState>)) => {
      if (recoveryBlocked) return false;
      // As a function it sees what is kept now, also what a card or a Shortcut added since this chat was drawn.
      const patch = typeof change === "function" ? change(stateRef.current) : change;
      const now = stateRef.current;
      const next = { ...now, ...patch };
      if (patch.text !== undefined && !patch.signs) next.signs = moved(now.text, patch.text, now.signs ?? []);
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
      store().removeItem(key);
      sessionStorage.removeItem(ownKey(key));
      if (store().getItem(key) !== null) return false;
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
      setAdded((count) => count + 1);
    };
    window.addEventListener(PREFILLED, prefilled);
    return () => window.removeEventListener(PREFILLED, prefilled);
  }, [key, recoveryBlocked, sessionId]);

  // Another window of this chat saved a newer text (they share the kept text on this computer): the newest edit wins.
  useEffect(() => {
    const changed = (event: StorageEvent) => {
      if (event.key !== key || event.storageArea !== localStorage || recoveryBlocked) return;
      const { state: saved, error } = read(key, sessionId);
      if (error) return;
      // Only the text: a message the other window is sending is its own to answer, not a failure of this one.
      const next = { ...stateRef.current, text: besideMessage(saved), signs: saved.signs ?? [] };
      stateRef.current = next;
      setState(next);
    };
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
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
        if (!locked.current && current.text.trim() !== "") return "words";
        return (
          current.pending !== null ||
          current.agentPending !== null ||
          !!current.meanwhile?.length ||
          !!current.outbox?.length
        );
      }),
    [],
  );

  return { state, added, update, storageError, recoveryBlocked, resolveRecovery, setLocked };
}
