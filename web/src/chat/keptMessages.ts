// What the person has sent from this window and hz has not settled yet, each message in an entry of its own. Two windows
// of one chat share the storage in the Mac app: with one text for all of it each would write over what the other sent.
// An entry that is gone was answered, or taken back in one of the windows, and then no window sends it any more.
import type { SchemaPointed } from "@/api/client";
import { areThings } from "@/chat/add/things";
import type { Thing } from "@/chat/add/types";
import { arePointed } from "@/chat/at/signs";
import { DRAFT_KEPT_MS, keptOnDisk, DRAFT_PREFIX as PREFIX } from "@/lib/keptDrafts";

/** In the Mac app on its own workspace a draft outlives the app (a day); where the page can't tell, it stays in the tab. */
export const store = (): Storage => (keptOnDisk() ? localStorage : sessionStorage);

export const REQUEST_ID = /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/;
/** The longest text kept in this tab: twice what hz accepts as one message, so that joining two never loses one. */
export const MAX_KEPT = 64_000;

/** What was before the person when they sent a message that could not go yet (`outbox.ts`). */
export type Seen = {
  /** The place of the newest answer in the record. */
  seq: number;
  /** The messages whose answers they expected before this one is read: the one that was being answered. */
  behind?: string[];
  /** The cards that waited for them. */
  cards?: string[];
  /** The answer was being stopped already. */
  stop?: boolean;
};

export type DurableRequest = {
  request_id: string;
  message: string;
  /** The photos, files and folders that go with it; with one of them it may be without words. */
  things?: Thing[];
  /** The connector the person picked for it (`place` of the list): the Heinzel looks there first. */
  place_first?: string;
  /** Its name, for the field when the message is taken back. */
  place_name?: string;
  /** What its words point at with an "@", and where each stands. */
  pointed?: SchemaPointed[];
  /** When it was sent, by this window's clock. Its words left the composer then; an older version kept them there too. */
  at?: string;
  accepted?: boolean;
  /** Sent while an answer was on its way: hz knows it as such, and only the same request is the same message. */
  steers?: boolean;
  /** Nobody had read it when the person pressed Stop; false once they said that it goes out. */
  held?: boolean;
  /** Something came that the person had not seen when they sent it: it goes only when they say so. */
  unseen?: boolean;
  seen?: Seen;
  /** hz gave no word when it got this one: it may have it. */
  lost?: boolean;
  /** hz did not take it, and the person has not said yet what becomes of it. */
  refused?: boolean;
  outcome?: "subscription_usage_limit";
  /** Why it got no answer, in one sentence, so that the line under it still says so after a reload. */
  reason?: string;
};

/** Where a message stands: its answer is awaited here, it was said into an answer, or hz has not been given it. */
export type Place = "pending" | "meanwhile" | "outbox";
export type Messages = { pending: DurableRequest | null; meanwhile?: DurableRequest[]; outbox?: DurableRequest[] };
export type Entry = { place: Place; request: DurableRequest; mine: boolean };
type Saved = Omit<Entry, "mine"> & { version: 1; session_id: string; saved_at: number; by: string; unsent: boolean };

const flag = (value: unknown) => value === undefined || typeof value === "boolean";
const strings = (value: unknown) =>
  value === undefined || (Array.isArray(value) && value.every((each) => typeof each === "string"));
const isSeen = (value: unknown): boolean => {
  if (value === undefined) return true;
  const seen = value as Partial<Seen> | null;
  return !!seen && typeof seen.seq === "number" && strings(seen.behind) && strings(seen.cards) && flag(seen.stop);
};

export function isRequest(value: unknown): value is DurableRequest {
  if (!value || typeof value !== "object") return false;
  const request = value as Partial<DurableRequest>;
  return (
    typeof request.request_id === "string" &&
    REQUEST_ID.test(request.request_id) &&
    typeof request.message === "string" &&
    (request.things === undefined || areThings(request.things)) &&
    (request.pointed === undefined || arePointed(request.pointed)) &&
    (request.place_first === undefined || typeof request.place_first === "string") &&
    (request.place_name === undefined || typeof request.place_name === "string") &&
    (request.message.length > 0 || Boolean(request.things?.length)) &&
    request.message.length <= MAX_KEPT &&
    (request.reason === undefined || typeof request.reason === "string") &&
    (request.at === undefined || (typeof request.at === "string" && !Number.isNaN(Date.parse(request.at)))) &&
    [request.accepted, request.steers, request.held, request.unseen, request.lost, request.refused].every(flag) &&
    isSeen(request.seen) &&
    (request.outcome === undefined || (request.outcome === "subscription_usage_limit" && request.accepted === true))
  );
}
export const areRequests = (value: unknown): boolean =>
  value === undefined || (Array.isArray(value) && value.every(isRequest));

/** In the order in which they were sent. */
export const inOrder = (requests: DurableRequest[]): DurableRequest[] =>
  requests.toSorted((one, other) => Date.parse(one.at ?? "") - Date.parse(other.at ?? "") || 0);

let last = 0;
/** Now, and later than every message this window has sent before: their order is that of their times. */
export function sentAt(): string {
  last = Math.max(Date.now(), last + 1);
  return new Date(last).toISOString();
}

const WINDOW = "hz.window";
let unnamed = "";
/** The name of this window, the same after a reload. */
function windowName(): string {
  try {
    const known = sessionStorage.getItem(WINDOW);
    if (known) return known;
    const name = crypto.randomUUID();
    sessionStorage.setItem(WINDOW, name);
    return name;
  } catch {
    unnamed ||= crypto.randomUUID();
    return unnamed;
  }
}

const keyOf = (sessionId: string, id: string) => `${PREFIX}${sessionId}/${id}`;
/** The message an entry of this chat's storage is about; null for every other key. */
export const messageIn = (sessionId: string, key: string | null): string | null =>
  key?.startsWith(keyOf(sessionId, "")) ? key.slice(keyOf(sessionId, "").length) : null;

function parsed(sessionId: string, id: string, raw: string): Saved | null {
  try {
    const saved = JSON.parse(raw) as Partial<Saved> | null;
    const right =
      saved?.version === 1 &&
      saved.session_id === sessionId &&
      typeof saved.saved_at === "number" &&
      ["pending", "meanwhile", "outbox"].includes(saved.place ?? "") &&
      isRequest(saved.request) &&
      saved.request.request_id === id;
    return right ? (saved as Saved) : null;
  } catch {
    return null;
  }
}

/** One message as it is kept now; null once it is gone, and when it can't be read. */
export function entryOf(sessionId: string, id: string): Entry | null {
  const raw = store().getItem(keyOf(sessionId, id));
  const saved = raw === null ? null : parsed(sessionId, id, raw);
  return saved && { place: saved.place, request: saved.request, mine: isMine(saved) };
}
const isMine = ({ by }: Saved) => store() === sessionStorage || by === windowName();

/** What this window shows of what is written, by message: it writes only what it has changed itself since. */
export type Known = Map<string, string>;
const encoded = (place: Place, request: DurableRequest) => JSON.stringify([place, request]);

/** Every message kept for this chat, and the entries nobody can read: one of those takes no other with it. */
export function readEntries(sessionId: string): { entries: Entry[]; damaged: string[] } {
  const area = store();
  const entries: Entry[] = [];
  const damaged: string[] = [];
  for (const key of Object.keys(area)) {
    const id = messageIn(sessionId, key);
    const raw = id === null ? null : area.getItem(key);
    if (id === null || raw === null) continue;
    const saved = parsed(sessionId, id, raw);
    if (!saved) damaged.push(key);
    // What hz has is in its record too. What it was never given is nowhere else, so that waits for the person.
    else if (area === localStorage && !saved.unsent && Date.now() - saved.saved_at > DRAFT_KEPT_MS)
      area.removeItem(key);
    else entries.push({ place: saved.place, request: saved.request, mine: isMine(saved) });
  }
  return { entries, damaged };
}

export const forgetDamaged = (sessionId: string): void => {
  for (const key of readEntries(sessionId).damaged) store().removeItem(key);
};

/** A message of this chat changed in this page: `from` is who changed it. */
export const KEPT = "hz:durable-message";
export type KeptChange = { sessionId: string; id: string; from: unknown };
const tell = (detail: KeptChange) => window.dispatchEvent(new CustomEvent(KEPT, { detail }));

function put(sessionId: string, place: Place, request: DurableRequest): void {
  const unsent = place === "outbox" || !request.accepted;
  const saved: Saved = {
    ...{ version: 1, session_id: sessionId, saved_at: Date.now(), by: windowName(), place, unsent, request },
  };
  const [key, value] = [keyOf(sessionId, request.request_id), JSON.stringify(saved)];
  store().setItem(key, value);
  if (store().getItem(key) !== value) throw new Error("The message could not be preserved in this tab.");
}

const placed = (messages: Messages): Map<string, [Place, DurableRequest]> =>
  new Map([
    ...(messages.outbox ?? []).map((each) => [each.request_id, ["outbox", each]] as const),
    ...(messages.meanwhile ?? []).map((each) => [each.request_id, ["meanwhile", each]] as const),
    ...(messages.pending ? [[messages.pending.request_id, ["pending", messages.pending]] as const] : []),
  ] as [string, [Place, DurableRequest]][]);

/** Takes these messages, as they are shown, for written: of them the ones in `kept` are. */
export const shownAs = (messages: Messages, kept: (id: string) => boolean): Known =>
  new Map([...placed(messages)].flatMap(([id, each]) => (kept(id) ? [[id, encoded(...each)] as const] : [])));

/** Write what has changed in `messages` since `known`, and nothing else. */
export function writeMessages(sessionId: string, messages: Messages, known: Known, from: unknown): void {
  const now = placed(messages);
  for (const id of [...known.keys()]) {
    if (now.has(id)) continue;
    store().removeItem(keyOf(sessionId, id));
    known.delete(id);
    tell({ sessionId, id, from });
  }
  for (const [id, [place, request]] of now) {
    const value = encoded(place, request);
    if (known.get(id) === value) continue;
    put(sessionId, place, request);
    known.set(id, value);
    tell({ sessionId, id, from });
  }
}

/** Change one message where no chat is open to do it (`carry.ts`); without a place it is gone. */
export function keepMessage(sessionId: string, id: string, place?: Place, request?: DurableRequest): void {
  if (place && request) put(sessionId, place, request);
  else store().removeItem(keyOf(sessionId, id));
  tell({ sessionId, id, from: null });
}

// What is on its way to hz right now, from this page: also from a chat that was left meanwhile.
let flying: ReadonlySet<string> = new Set();
const listeners = new Set<() => void>();
const change = (next: ReadonlySet<string>) => {
  flying = next;
  for (const listener of listeners) listener();
};
export const flyingNow = (): ReadonlySet<string> => flying;
export function subscribeFlying(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
/** This message goes to hz now; what comes back says that it is no longer on its way. */
export function takesOff(id: string): () => void {
  change(new Set([...flying, id]));
  return () => change(new Set([...flying].filter((each) => each !== id)));
}
