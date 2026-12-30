// What the person has sent and what can't go to hz yet (ADR 0157): how the answer before it stands is still being read,
// that answer is being stopped, or another message goes first. It has left the field with the press, stands in the
// conversation and goes by itself, in its order. What is typed next is the next message, never a part of this one.
//
// This file alone decides whether something may go. Everything that sends asks here, also for a chat that was left.
import type { SchemaSessionMessage, SchemaSessionSnapshot } from "@/api/schema";
import type { DurableComposerState } from "@/chat/durableDraft";
import { type DurableRequest, type Entry, inOrder, type Messages, type Seen } from "@/chat/keptMessages";

/** Where a message goes: into the answer that runs, to hz as the next one, behind the words held since a Stop, or not yet. */
export type Way = "joins" | "goes" | "releases" | "waits";

/** What decides it, as this window knows it now. */
export type Standing = {
  /** The conversation is here, and so is how an answer of another window stands. */
  read: boolean;
  /** An answer runs that hears words: this window's own or another one's. */
  answering: boolean;
  /** A Stop was pressed, and the answer has not ended yet. */
  stopping: boolean;
  /** Something sent before is on its way to hz right now: hz keeps the order in which it gets them. */
  flying: boolean;
  /** This window has a message of its own on its way, or one that has no answer and is not left. */
  own: boolean;
  /** Another window's message got no answer: that is settled first. */
  failed: boolean;
  /** Something sent before is asked for next. */
  before: boolean;
  /** Words wait since a Stop; the next message takes them along. */
  held: boolean;
  /** No message can be answered or kept now. */
  blocked: boolean;
};

/** Words alone go into an answer that runs; a file, a connector or an "@" has an answer of its own. */
export const isPlain = (request: Pick<DurableRequest, "things" | "place_first" | "pointed">): boolean =>
  !request.things?.length && !request.place_first && !request.pointed?.length;

export function wayOf(plain: boolean, now: Standing): Way {
  if (!now.read || now.stopping || now.flying) return "waits";
  if (plain && now.answering) return "joins";
  if (now.own || now.failed || now.before || now.blocked) return "waits";
  return now.held ? "releases" : "goes";
}

/** Whether the next of the words that hz has is asked for now: they were said into an answer that is over. */
export const mayAsk = (now: Pick<Standing, "read" | "own" | "answering" | "stopping" | "blocked">): boolean =>
  now.read && !now.own && !now.answering && !now.stopping && !now.blocked;

// What the person had not seen -----------------------------------------------------------------------------------------

type Record = Pick<SchemaSessionSnapshot, "messages" | "queue_head">;
/** Every message of the Heinzel that may ask or offer something; the receipt "I have read that" does not. */
const answers = (record: Record | undefined): SchemaSessionMessage[] =>
  (record?.messages ?? []).filter((each) => each.role === "assistant" && !each.took_in);
/** The place of the newest one. */
export const newestSeen = (record: Record | undefined): number => Math.max(0, ...answers(record).map(({ seq }) => seq));

// A possible confirmation can only answer what stood there at the press. Even the answer already running can make a
// new offer. Err on the side of waiting: these include the first words of the replies in _yes_order.py and replies
// to cards. This never grants permission; it only removes an exception to waiting.
const starters = new Set(
  (
    "of certainly gladly please do go save exactly correct right jo na gern bitte natürlich sicher unbedingt genau " +
    "richtig in mach tu leg speicher speichere speichers send open put allow schick schicke sende senden öffne bestätige"
  ).split(" "),
);

// An agreement can follow a preamble, or use the person's own words.
const assent = new Set(
  (
    "yes yeah yep yup ok okay sure agree agreed approve approved confirm confirmed proceed absolutely definitely " +
    "ja jep klar gerne passt einverstanden zustimmung zugestimmt bestätigt genehmigt 👍 👌 ✅ ✔"
  ).split(" "),
);
const phrases = [
  "sounds good",
  "sounds great",
  "sounds fine",
  "that works",
  "works for me",
  "looks good",
  "go ahead",
  "do it",
  "send it",
  "send that",
  "go for it",
  "you may",
  "klingt gut",
  "klingt super",
  "stimme zu",
  "bin dafür",
  "in ordnung",
  "mach das",
  "mach es",
  "schick es",
  "schick das",
  "sende es",
  "sende das",
];

export function possibleConfirmation({ message }: DurableRequest): boolean {
  // Match the German sharp S expansion in Python's casefold, including uppercase ẞ. Compatibility
  // normalization handles long s and ligatures. Never change the actual words that are sent.
  const words =
    message
      .normalize("NFKC")
      .toLowerCase()
      .replaceAll("ß", "ss")
      .match(/[\p{L}\p{N}]+|[👍👌✅✔]/gu) ?? [];
  if (starters.has(words[0] ?? "") || words.some((word) => assent.has(word))) return true;
  const text = ` ${words.join(" ")} `;
  return phrases.some((phrase) => text.includes(` ${phrase} `));
}

export function beforeSending(request: DurableRequest): Pick<DurableRequest, "seen"> {
  const { seen } = request;
  return seen?.behind?.length && possibleConfirmation(request) ? { seen: { ...seen, behind: [] } } : request;
}

/**
 * What has come since a message was sent that still waits: "news", the person had not seen it, so that the words would
 * answer something else than they were written to; "stopped", the answer it waited behind was stopped.
 *
 * The one answer that is no news is that to a message in `behind`: it was running when they sent, and they sent behind
 * it knowingly. It counts only while that message is neither open nor left, for then the answer is another one's. A
 * card that comes while such an answer is awaited belongs to it.
 */
export function whatCame(
  { seen }: Pick<DurableRequest, "seen">,
  record: Record | undefined,
  left: ReadonlySet<string>,
  cards: readonly string[] = [],
): "news" | "stopped" | null {
  if (!record || !seen) return null;
  const since = answers(record).filter(({ seq }) => seq > seen.seq);
  const answered = (seen.behind ?? []).filter(
    (id) =>
      id !== record.queue_head?.id &&
      !left.has(id) &&
      record.messages?.some((each) => each.id === id) &&
      !record.messages.some((each) => each.took_in === id),
  );
  if (since.length > answered.length || since.some((each) => each.job_run)) return "news";
  if (!seen.behind?.length && cards.some((card) => !seen.cards?.includes(card))) return "news";
  return !seen.stop && since.some((each) => each.ending === "stopped") ? "stopped" : null;
}

/** Whether this message goes now, and how; "holds" and "stopped": from now on it waits for the person. */
export function nextStep(
  request: DurableRequest,
  now: Standing,
  came: ReturnType<typeof whatCame>,
): Way | "holds" | "stopped" {
  if (request.refused || (request.unseen && request.held)) return "waits";
  // A read that says "running" can already be stale when it arrives. Neither this window nor a background
  // delivery may infer consent from it. Once the wait for that read ends, offer a fresh press instead.
  if (came === "news" || ((now.read || request.held || request.lost) && possibleConfirmation(request))) return "holds";
  if (request.held) return "waits";
  if (came === "stopped") return "stopped";
  const way = wayOf(isPlain(request), now);
  // hz may have it, and its word got lost: it goes as the very same message, and not again and again into this answer.
  return way === "joins" && request.lost ? "waits" : way;
}

/** The first message whose turn it is. What waits for the person's word holds up nothing that they send later. */
export const firstOf = (outbox: DurableRequest[] | undefined): DurableRequest | undefined =>
  outbox?.find((each) => !each.held);
/** Whether words wait since a Stop, which the next message takes along. */
export const anyHeld = (outbox: DurableRequest[] | undefined): boolean =>
  !!outbox?.some((each) => each.held && !each.unseen && !possibleConfirmation(each));

// What becomes of them -------------------------------------------------------------------------------------------------

/** These messages without that one, for a change of the composer; undefined when none is left. */
export function without(requests: DurableRequest[] | undefined, id: string): DurableRequest[] | undefined {
  const others = (requests ?? []).filter((each) => each.request_id !== id);
  return others.length ? others : undefined;
}
const has = (requests: DurableRequest[] | undefined, id: string) => !!requests?.some((each) => each.request_id === id);
const withOne = (requests: DurableRequest[] | undefined, request: DurableRequest) =>
  inOrder([...(without(requests, request.request_id) ?? []), request]);

/** hz did not take it: it stands here, in its place, until the person decides. */
export const refused = (now: Pick<Messages, "outbox">, request: DurableRequest, reason: string): DurableRequest[] =>
  withOne(now.outbox, { ...request, refused: true, ...(reason ? { reason } : {}) });

/** No word from hz: it may have it. The record says so, or it goes once more as the very same message (`steers`). */
export const lost = (now: Pick<Messages, "outbox">, request: DurableRequest): DurableRequest[] =>
  withOne(now.outbox, { ...request, lost: true });

/** A message the person sends off again: what they see now is what they answer. */
const afresh = (
  { refused: _r, reason: _w, held: _h, unseen: _u, lost: _l, ...request }: DurableRequest,
  seen: Seen,
) => ({
  ...request,
  seen,
});

/** Another try, as the very same message. */
export const onceMore = (now: Pick<Messages, "outbox">, id: string, seen: Seen): DurableRequest[] | undefined =>
  now.outbox?.map((each) => (each.request_id === id ? afresh(each, seen) : each));

/**
 * A confirmation has its own button and never goes with a group. Other messages go together with "Send now";
 * the next message takes along only what waits since a Stop. `said`: those hz has already, which are answered first.
 * Each expects the answers to the ones before it.
 */
export function released(
  now: Pick<Messages, "outbox">,
  seen: Seen,
  said: string[],
  all: boolean,
): DurableRequest[] | undefined {
  const before = [...(seen.behind ?? []), ...said];
  return now.outbox?.map((each) => {
    const goes = each.held && (all || !each.unseen) && !possibleConfirmation(each);
    if (!goes && (each.held || each.refused)) return each;
    const next = goes
      ? afresh(each, { ...seen, behind: [...before] })
      : { ...each, seen: { ...(each.seen ?? seen), behind: [...(each.seen?.behind ?? []), ...before] } };
    before.push(each.request_id);
    return next;
  });
}

/** A Stop: whatever waits now waits for the person. `later`: the answer ended, and what was sent after the Stop goes. */
export const stopped = (now: Pick<Messages, "outbox">, later = false): DurableRequest[] | undefined =>
  now.outbox?.map((each) => (each.refused || (later && each.seen?.stop) ? each : { ...each, held: true }));

/** Something came that the person had not seen when they sent these. */
export const heldBack = (now: Pick<Messages, "outbox">, ids: ReadonlySet<string>): DurableRequest[] | undefined =>
  now.outbox?.map((each) => (ids.has(each.request_id) ? { ...each, held: true, unseen: true } : each));

/** A message never got to hz, so that its answer was not running: an answer to it later on is news to those behind. */
export const notBehind = (now: Pick<Messages, "outbox">, id: string): DurableRequest[] | undefined =>
  now.outbox?.map((each) =>
    each.seen?.behind?.includes(id)
      ? { ...each, seen: { ...each.seen, behind: each.seen.behind.filter((other) => other !== id) } }
      : each,
  );

/**
 * What the record shows of the messages in here, for hz has those: they leave, and one that has no answer yet is asked
 * for like any other that was said meanwhile. Null when it shows none.
 */
export function arrivedAtHz(
  now: DurableComposerState,
  record: Record | undefined,
  flying: ReadonlySet<string>,
): Partial<DurableComposerState> | null {
  const rows = record?.messages ?? [];
  const row = (id: string) => rows.find((each) => each.id === id);
  const there = (now.outbox ?? []).filter((each) => row(each.request_id));
  const own = now.pending && !now.pending.accepted && !flying.has(now.pending.request_id) ? now.pending : null;
  const ownThere = own && row(own.request_id) ? own : null;
  if (!there.length && !ownThere) return null;
  const head = record?.queue_head;
  const open = there.filter(({ request_id: id }) => {
    const seq = row(id)?.seq ?? 0;
    return !!head && head.seq <= seq && !rows.some((each) => each.took_in === id);
  });
  const outbox = (now.outbox ?? []).filter((each) => !there.includes(each));
  const meanwhile = open.reduce<DurableRequest[] | undefined>((all, each) => {
    const { refused: _r, reason: _w, lost: _l, held, unseen, seen: _s, ...request } = each;
    return withOne(all, { ...request, ...(held && !unseen ? { held } : {}), accepted: true });
  }, now.meanwhile);
  return {
    outbox: outbox.length ? outbox : undefined,
    meanwhile,
    ...(ownThere ? { pending: { ...ownThere, accepted: true, reason: undefined } } : {}),
  };
}

const stays = (request: DurableRequest): DurableRequest =>
  request.refused ? request : { ...request, held: true, unseen: true };

/**
 * A chat that is opened, or loaded anew: nobody knows what the person has seen since. What hz was not given stands
 * there and waits for them; what this page is just giving to hz goes on. `theirs`: another window was sending these.
 */
export function reopened(
  now: DurableComposerState,
  theirs: DurableRequest[],
  flying: ReadonlySet<string>,
): DurableComposerState {
  const { outbox, meanwhile, ...rest } = now;
  const said = (meanwhile ?? []).filter((each) => each.accepted || flying.has(each.request_id));
  const waits = [...(outbox ?? []), ...theirs, ...(meanwhile ?? []).filter((each) => !said.includes(each))]
    .filter((each) => each.request_id !== now.pending?.request_id)
    .map((each) => (each.steers === undefined && has(meanwhile, each.request_id) ? { ...each, steers: true } : each))
    .map(stays);
  return {
    ...rest,
    ...(said.length ? { meanwhile: said } : {}),
    ...(waits.length ? { outbox: inOrder(waits) } : {}),
  };
}

/** Another window, or this chat as it was open before, changed a message that is shown here. */
export function followed(
  now: DurableComposerState,
  id: string,
  entry: Entry | null,
  flying: ReadonlySet<string>,
): DurableComposerState {
  const shown =
    now.pending?.request_id === id
      ? now.pending
      : [...(now.meanwhile ?? []), ...(now.outbox ?? [])].find((each) => each.request_id === id);
  if (!shown) return now;
  const bare = {
    ...now,
    pending: now.pending?.request_id === id ? null : now.pending,
    meanwhile: without(now.meanwhile, id),
    outbox: without(now.outbox, id),
  };
  if (!entry) return bare; // answered, or taken back: gone in one window is gone in all
  const { place, request, mine } = entry;
  // This page is giving it to hz itself, and hears what comes of that.
  if (flying.has(id) && !mine) return now;
  if (place === "pending") {
    if (mine || now.pending?.request_id === id) return { ...bare, pending: request };
    // The record has it now, with its answer.
    if (request.accepted) return bare;
  }
  if (place === "meanwhile" && (request.accepted || flying.has(id)))
    return { ...bare, meanwhile: withOne(bare.meanwhile, request) };
  // Only its own window sends it by itself.
  return { ...bare, outbox: withOne(bare.outbox, stays(request)) };
}
