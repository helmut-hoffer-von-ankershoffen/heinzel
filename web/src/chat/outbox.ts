// What the person has sent and what can't go to hz yet (ADR 0157): how the answer before it stands is still being read,
// that answer is being stopped, or another message goes first. It has left the field with the press, stands in the
// conversation and goes by itself, in its order. What is typed next is the next message, never a part of this one.
import type { DurableComposerState, DurableRequest } from "@/chat/durableDraft";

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
  /** This window has a message of its own on its way, or one that has no answer and is not left. */
  own: boolean;
  /** Another window's message got no answer: that is settled first. */
  failed: boolean;
  /** Something sent before is on its way to hz, or is asked for next. */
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
  if (!now.read || now.stopping) return "waits";
  if (plain && now.answering) return "joins";
  if (now.own || now.failed || now.before || now.blocked) return "waits";
  return now.held ? "releases" : "goes";
}

/** These messages without that one, for a change of the composer; undefined when none is left. */
export function without(requests: DurableRequest[] | undefined, id: string): DurableRequest[] | undefined {
  const others = (requests ?? []).filter((each) => each.request_id !== id);
  return others.length ? others : undefined;
}

/** hz did not take it: it stands here, in its place, until the person decides. */
export const refused = (now: DurableComposerState, request: DurableRequest, reason: string): DurableRequest[] =>
  [...(now.outbox ?? []), { ...request, refused: true, ...(reason ? { reason } : {}) }].sort(
    (one, other) => Date.parse(one.at ?? "") - Date.parse(other.at ?? "") || 0,
  );

/** Another try, as the very same message. */
export const onceMore = (now: DurableComposerState, id: string): DurableRequest[] | undefined =>
  now.outbox?.map((each) => {
    if (each.request_id !== id) return each;
    const { refused: _refused, reason: _reason, ...request } = each;
    return request;
  });
