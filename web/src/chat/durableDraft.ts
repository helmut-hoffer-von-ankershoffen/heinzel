import { useCallback, useEffect, useRef, useState } from "react";
import { authorityEpoch, token } from "@/api/token";
import { areSigns, moved, type Sign, signsOf, standing } from "@/chat/at/signs";
import {
  areRequests,
  type DurableRequest,
  entryOf,
  flyingNow,
  forgetDamaged,
  inOrder,
  isRequest,
  KEPT,
  type KeptChange,
  type Known,
  MAX_KEPT,
  type Messages,
  messageIn,
  REQUEST_ID,
  readEntries,
  shownAs,
  store,
  writeMessages,
} from "@/chat/keptMessages";
import { followed, reopened } from "@/chat/outbox";
import { registerReloadHold, registerUpdatePreparation } from "@/features/runtime/updates/work";
import { DRAFT_KEPT_MS, expireDrafts, DRAFT_PREFIX as PREFIX, writingStopped } from "@/lib/keptDrafts";

export type { DurableRequest } from "@/chat/keptMessages";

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

/** What the person types is at most this, as much as hz takes as one message; what is put together from several texts
 *  may be longer and is never cut. */
export const COMPOSER_LENGTH = 32_000;
export type DurableComposerState = {
  text: string;
  /** The chosen things in `text`; none is the same as an empty list. */
  signs?: Sign[];
  pending: DurableRequest | null;
  agentPending: DurableRequest | null;
  checkInRequest: string | null;
  /** Words sent while an answer was on its way, until hz said that they were heard or answered; mostly absent. */
  meanwhile?: DurableRequest[];
  /** Sent, and hz has not been given it yet, or it may never have got there (`outbox.ts`); mostly absent. */
  outbox?: DurableRequest[];
};

/** The text of the chat; its messages are kept beside it, each for itself. An older version kept all in one. */
type SavedComposer = { version: 1; session_id: string; saved_at?: number } & DurableComposerState;
const empty = (): DurableComposerState => ({ text: "", pending: null, agentPending: null, checkInRequest: null });

/** `state`: what is kept. `theirs`: messages other windows were still sending. `error`: something can't be read. */
type Read = { state: DurableComposerState; theirs: DurableRequest[]; error: boolean; known: Known };

/** The kept text, and in one of an older version the messages too; null when nobody can read it. */
function readText(key: string, sessionId: string): DurableComposerState | null {
  takeOverTab(key);
  const raw = store().getItem(key);
  if (raw === null) return empty();
  const value: unknown = JSON.parse(raw);
  if (!value || typeof value !== "object") return null;
  const saved = value as Partial<SavedComposer>;
  if (store() === localStorage && typeof saved.saved_at === "number" && Date.now() - saved.saved_at > DRAFT_KEPT_MS) {
    store().removeItem(key); // a day old: let it go
    return empty();
  }
  if (
    saved.version !== 1 ||
    saved.session_id !== sessionId ||
    typeof saved.text !== "string" ||
    saved.text.length > MAX_KEPT ||
    (saved.pending && !isRequest(saved.pending)) ||
    (saved.agentPending !== null && !isRequest(saved.agentPending)) ||
    (saved.checkInRequest !== null &&
      (typeof saved.checkInRequest !== "string" || !REQUEST_ID.test(saved.checkInRequest))) ||
    !areRequests(saved.meanwhile) ||
    !areRequests(saved.outbox)
  )
    return null;
  return {
    text: saved.text,
    ...(areSigns(saved.signs) ? { signs: standing(saved.text, saved.signs) } : {}),
    pending: saved.pending ?? null,
    agentPending: saved.agentPending ?? null,
    checkInRequest: saved.checkInRequest ?? null,
    ...(saved.meanwhile?.length ? { meanwhile: saved.meanwhile } : {}),
    ...(saved.outbox?.length ? { outbox: saved.outbox } : {}),
  };
}

function read(key: string, sessionId: string): Read {
  try {
    const { entries, damaged } = readEntries(sessionId);
    const ids = new Set(entries.map(({ request }) => request.request_id));
    let text: DurableComposerState | null = null;
    try {
      text = readText(key, sessionId);
    } catch {
      // No text can be made of it.
    }
    const { pending, meanwhile = [], outbox = [], ...words } = text ?? empty();
    const old = (each: DurableRequest) => !ids.has(each.request_id);
    const at = (place: string) => entries.filter((each) => each.place === place);
    // A message that hz has is waited for in every window; one that is on its way only where it was sent.
    const own = at("pending").find(({ mine }) => mine) ?? at("pending").find(({ request }) => request.accepted);
    const said = inOrder([...meanwhile.filter(old), ...at("meanwhile").map(({ request }) => request)]);
    const waits = inOrder([...outbox.filter(old), ...at("outbox").map(({ request }) => request)]);
    const state = {
      ...words,
      pending: own?.request ?? (pending && old(pending) ? pending : null),
      ...(said.length ? { meanwhile: said } : {}),
      ...(waits.length ? { outbox: waits } : {}),
    };
    return {
      state,
      theirs: at("pending")
        .filter(({ mine, request }) => !mine && !request.accepted)
        .map(({ request }) => request),
      error: text === null || damaged.length > 0,
      known: shownAs(state, (id) => ids.has(id)),
    };
  } catch {
    return { state: empty(), theirs: [], error: true, known: new Map() };
  }
}

/** Everything in here that is not a message on its way. */
const words = ({ text, signs, agentPending, checkInRequest }: DurableComposerState) =>
  text || agentPending || checkInRequest
    ? { text, ...(signs?.length ? { signs } : {}), pending: null, agentPending, checkInRequest }
    : null;
const hasWork = (state: DurableComposerState): boolean =>
  Boolean(words(state) || state.pending || state.meanwhile?.length || state.outbox?.length);

/** `known`: what is written already, so that another window's change of another message stays as it is. */
function write(key: string, sessionId: string, state: DurableComposerState, known: Known, from?: unknown): void {
  // Signed out: nothing of it goes back to disk, until the app puts a new session into the page.
  if (hasWork(state) && store() === localStorage && writingStopped() && token() === null) return;
  writeMessages(sessionId, state, known, from);
  const kept = words(state);
  if (!kept) {
    store().removeItem(key);
    if (store().getItem(key) !== null) throw new Error("The saved message could not be cleared.");
    return;
  }
  const value: SavedComposer = { version: 1, session_id: sessionId, saved_at: Date.now(), ...kept };
  const encoded = JSON.stringify(value);
  store().setItem(key, encoded);
  if (store().getItem(key) !== encoded) throw new Error("The message could not be preserved in this tab.");
}

/** The messages of a chat that is not open (`carry.ts`); null when they can't be read. */
export function messagesOf(sessionId: string): Messages | null {
  const { state, error } = read(`${PREFIX}${sessionId}`, sessionId);
  return error ? null : state;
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
  const { state, error, known } = read(key, sessionId);
  if (error) return false;
  try {
    write(key, sessionId, { ...state, text: joined(state.text, text) }, known);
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

/** A chat that is opened, or loaded anew: what hz was not given yet no longer goes by itself. */
function opened(key: string, sessionId: string): Read {
  const found = read(key, sessionId);
  const state = reopened(found.state, found.theirs, flyingNow());
  const kept = (id: string) => found.known.has(id) || found.theirs.some((each) => each.request_id === id);
  return { ...found, state, known: shownAs(state, kept) };
}

/** Keep unsent and idempotently retryable work in this tab, scoped to one durable session. */
export function useDurableDraft(sessionId: string, authority?: number) {
  const key = `${PREFIX}${sessionId}`;
  const [initial] = useState(() => {
    expireDrafts();
    return opened(key, sessionId);
  });
  const [state, setState] = useState(initial.state);
  const stateRef = useRef(state);
  const known = useRef(initial.known);
  /** Who changed a message: this chat as it is open now. */
  const [self] = useState(() => ({}));
  /** Whose words these are (`authority`): under another sign-in nothing of them is read, written or sent. */
  const ours = useCallback(() => authority === undefined || authorityEpoch() === authority, [authority]);
  const mounted = useRef(true);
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
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  /** What is kept now. The chat was left: it may be open again by now, and what was written since is not written over. */
  const now = useCallback((): DurableComposerState => {
    if (!mounted.current && ours()) {
      const { state: kept, known: written, error } = read(key, sessionId);
      if (!error) [stateRef.current, known.current] = [kept, written];
    }
    return stateRef.current;
  }, [key, ours, sessionId]);

  /** `whole`: a message leaves the field only when it is kept; else nothing changes, and it is said that it can't be. */
  const update = useCallback(
    (
      change: Partial<DurableComposerState> | ((now: DurableComposerState) => Partial<DurableComposerState>),
      { whole = false } = {},
    ) => {
      if (recoveryBlocked || !ours()) return false;
      // As a function it sees what is kept now, also what a card or a Shortcut added since this chat was drawn.
      const before = now();
      const patch = typeof change === "function" ? change(before) : change;
      const next = { ...before, ...patch };
      if (patch.text !== undefined && !patch.signs) next.signs = moved(before.text, patch.text, before.signs ?? []);
      const show = (shown: DurableComposerState) => {
        stateRef.current = shown;
        setState(shown);
      };
      if (!whole) show(next);
      try {
        write(key, sessionId, next, known.current, self);
        if (whole) show(next);
        setStorageError(false);
        return true;
      } catch {
        if (whole) {
          try {
            write(key, sessionId, before, known.current, self);
          } catch {
            // As much of it as there was stays in this window.
          }
        }
        setStorageError(true);
        return false;
      }
    },
    [key, now, ours, recoveryBlocked, self, sessionId],
  );

  /** Lets go of what nobody can read, and of nothing else. */
  const resolveRecovery = useCallback((): boolean => {
    try {
      forgetDamaged(sessionId);
      let again = opened(key, sessionId);
      if (again.error) {
        store().removeItem(key);
        again = opened(key, sessionId);
      }
      if (again.error) return false;
      stateRef.current = again.state;
      known.current = again.known;
      setState(again.state);
      setStorageError(false);
      setRecoveryBlocked(false);
      return true;
    } catch {
      setStorageError(true);
      return false;
    }
  }, [key, sessionId]);

  // A card's "Ask <Name>" prefilled this composer while it is shown: take the text it saved.
  useEffect(() => {
    const prefilled = (event: Event) => {
      if ((event as CustomEvent<string>).detail !== sessionId || recoveryBlocked) return;
      const { state: saved, error } = read(key, sessionId);
      if (error) return;
      const next = { ...stateRef.current, text: saved.text, signs: saved.signs ?? [] };
      stateRef.current = next;
      setState(next);
      setAdded((count) => count + 1);
    };
    window.addEventListener(PREFILLED, prefilled);
    return () => window.removeEventListener(PREFILLED, prefilled);
  }, [key, recoveryBlocked, sessionId]);

  // Another window of this chat saved a newer text (they share the kept text on this computer): the newest edit wins. A
  // message that this window shows is as the other one left it: sent, or gone because it was taken back there.
  useEffect(() => {
    const follow = (id: string) => {
      const next = followed(stateRef.current, id, entryOf(sessionId, id), flyingNow());
      const shown = shownAs(next, (each) => each === id).get(id);
      if (shown) known.current.set(id, shown);
      else known.current.delete(id);
      if (next === stateRef.current) return;
      stateRef.current = next;
      setState(next);
    };
    const changed = (event: StorageEvent) => {
      if (event.storageArea !== localStorage || store() !== localStorage || recoveryBlocked) return;
      const id = messageIn(sessionId, event.key);
      // Its answer has ended for another window: here that is heard with the answer itself.
      const own = stateRef.current.pending;
      if (id !== null && own?.accepted && own.request_id === id && entryOf(sessionId, id) === null) return;
      if (id !== null) return follow(id);
      if (event.key !== key) return;
      const { state: saved, error } = read(key, sessionId);
      if (error) return;
      // Only the text: a message the other window is sending is its own to answer, not a failure of this one.
      const next = { ...stateRef.current, text: besideMessage(saved), signs: saved.signs ?? [] };
      stateRef.current = next;
      setState(next);
    };
    const here = (event: Event) => {
      const { sessionId: chat, id, from } = (event as CustomEvent<KeptChange>).detail;
      if (chat === sessionId && from !== self && !recoveryBlocked && ours()) follow(id);
    };
    window.addEventListener("storage", changed);
    window.addEventListener(KEPT, here);
    return () => {
      window.removeEventListener("storage", changed);
      window.removeEventListener(KEPT, here);
    };
  }, [key, ours, recoveryBlocked, self, sessionId]);

  useEffect(
    () =>
      registerUpdatePreparation(() => {
        if (recoveryBlocked || storageError)
          throw new Error("The durable message could not be preserved; resolve it before updating.");
        write(key, sessionId, stateRef.current, known.current, self);
      }),
    [key, recoveryBlocked, self, sessionId, storageError],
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
          // One that waits for the person's word waits as well after a reload.
          !!current.outbox?.some((each) => !each.held)
        );
      }),
    [],
  );

  return { state, now, added, update, storageError, recoveryBlocked, resolveRecovery, setLocked };
}
