// Words sent while an answer is on its way (ADR 0157). hz takes them like any message, and the Heinzel reads them at
// its next step: the message says so, and then that it was read. When the answer needs no further step, the message
// gets an answer of its own as soon as that one is there, also after a reload. After a Stop it waits for the person.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { keys } from "@/api/keys";
import type { SchemaSessionMessage, SchemaSessionSnapshot } from "@/api/schema";
import { authorityEpoch } from "@/api/token";
import { type DurableComposerState, type DurableRequest, givenBack } from "@/chat/durableDraft";
import { type Asked, withAsked } from "@/chat/endedTurn";
import { leaveTurn } from "@/chat/failedTurn";
import { handOver, takenBack } from "@/chat/handOver";
import { flyingNow, type Seen, subscribeFlying } from "@/chat/keptMessages";
import type { MessageStateKind } from "@/chat/MessageState";
import { heldBack, lost, possibleConfirmation, refused, released, stopped as stoppedNow, without } from "@/chat/outbox";
import { useTurnAction } from "@/chat/UncertainTurnRecovery";

type Composer = {
  update: (change: (now: DurableComposerState) => Partial<DurableComposerState>, how?: { whole?: boolean }) => boolean;
  /** What is kept now, also once the chat was left. */
  now: () => DurableComposerState;
  /** Whose words they are. */
  authority: number;
  /** Puts what went along with a message back above the field. */
  giveBack: (request: DurableRequest) => void;
};

/** Which message a turn has taken in, from the event of its answer; null for every other event. */
function heardIn(event: { event: string; data: unknown }): string | null {
  const id = event.event === "heard" ? (event.data as { request_id?: unknown } | null)?.request_id : null;
  return typeof id === "string" ? id : null;
}

/** The newest answer to the person. What a job reports in between answers none of their words. */
const newestAnswer = (messages: SchemaSessionMessage[]) =>
  messages.findLast((each) => each.role === "assistant" && !each.took_in && !each.job_run);

/** Whether words this window holds back have their end: another device sent them on, and an answer came after them. */
function isOver({ request_id, held }: DurableRequest, record: SchemaSessionSnapshot | undefined): boolean {
  const messages = record?.messages ?? [];
  const seq = messages.find((each) => each.id === request_id)?.seq;
  const head = record?.queue_head;
  return !!held && !!seq && seq < (newestAnswer(messages)?.seq ?? 0) && (!head || seq < head.seq);
}

/**
 * What waits since a Stop, as every device finds it in the record: the person's words from the first one without an
 * answer up to an answer they stopped. hz begins nothing of it by itself either (`_went_on` in `_taken_up.py`). With
 * a file or an "@" the message can't go back into the field as words, so it keeps the line of any other that waits.
 */
export function sinceStop(record: SchemaSessionSnapshot | undefined, left: ReadonlySet<string>): DurableRequest[] {
  const messages = record?.messages ?? [];
  const head = record?.queue_head;
  const last = newestAnswer(messages);
  if (!head || last?.ending !== "stopped" || head.seq > last.seq) return [];
  const waits = messages.filter(
    (each) =>
      each.role === "user" &&
      each.seq >= head.seq &&
      each.seq < last.seq &&
      (!each.job_run || each.id === head.id) &&
      !left.has(each.id) &&
      !messages.some((other) => other.took_in === each.id),
  );
  const words = waits.every(
    (each) =>
      each.origin !== "daemon" &&
      each.status !== "expired" &&
      !each.job_run &&
      !each.attachment_ids?.length &&
      !each.pointed?.length,
  );
  if (!words) return [];
  return waits.map(({ id, text, at }) => ({ request_id: id, message: text, at, accepted: true }));
}

/** `left`: the messages hz has set aside; one of them has its own line, and is not sent on by itself. */
export function useMeanwhile(
  sessionId: string,
  kept: DurableRequest[] | undefined,
  left: ReadonlySet<string>,
  { update, now: keptNow, authority, giveBack }: Composer,
  record: SchemaSessionSnapshot | undefined,
  /** What this window is having answered right now. */
  pending: string | undefined,
  /** The first message without an answer, once another device has its answer begun. */
  begun: string | undefined,
) {
  const client = useQueryClient();
  const readBy = new Set(record?.messages?.map((each) => each.took_in));
  const stopped = sinceStop(record, left).filter((each) => each.request_id !== pending);
  const ended = (each: DurableRequest) => readBy.has(each.request_id) || isOver(each, record);
  const own = (kept ?? []).filter((each) => !left.has(each.request_id) && !ended(each));
  // What the person decided in this window comes before what the record says.
  const waiting: DurableRequest[] = [
    ...stopped.map((each) => ({ held: true, ...each, ...own.find((mine) => mine.request_id === each.request_id) })),
    ...own.filter((mine) => !stopped.some((each) => each.request_id === mine.request_id)),
  ].filter((each) => !each.held || each.request_id !== begun);
  /** What this window saw being read; after a reload the record says it. */
  const [heard, setHeard] = useState<ReadonlySet<string>>(new Set());
  /** What is on its way to hz right now, from this window. */
  const [flying, setFlying] = useState(flyingNow);
  // Drawn together with what came of it: a draw of its own would show one message in two states.
  useEffect(() => {
    const heardOf = () => setFlying(flyingNow());
    heardOf();
    return subscribeFlying(heardOf);
  }, []);
  const forget = (id: string) => update((now) => ({ meanwhile: without(now.meanwhile, id) }));
  const endedNow = (kept ?? []).find(ended)?.request_id;
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each message that the record says has its end
  useEffect(() => {
    if (endedNow) forget(endedNow);
  }, [endedNow]);
  /**
   * Hands the words to hz, out of the field or of what waited. `asked`: the message that is being answered, which stands
   * before them. When hz refuses them they stay in the conversation and say so: in the field again they would run into
   * what is being typed.
   */
  const say = async (given: DurableRequest, asked: Asked | null): Promise<void> => {
    const { request_id, message, at = "" } = given;
    // Kept before it goes: whatever comes of it, another try has to be the same message.
    const request: DurableRequest = { ...given, steers: true };
    const goes = update(
      (now) => ({
        ...(now.outbox?.some((each) => each.request_id === request_id)
          ? { outbox: without(now.outbox, request_id) }
          : { text: "" }),
        meanwhile: [...(now.meanwhile ?? []), request],
      }),
      { whole: true },
    );
    if (!goes) return;
    const came = await handOver(sessionId, request, authority);
    if (authorityEpoch() !== authority) return; // somebody else is signed in: nothing of it is theirs to see
    const now = keptNow().meanwhile?.find((each) => each.request_id === request_id);
    if (!now) {
      if (came.what !== "refused") await takenBack(sessionId, request_id, authority);
      return void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
    }
    if (came.what === "taken") {
      update((kept) => ({
        meanwhile: kept.meanwhile?.map((each) => (each.request_id === request_id ? { ...each, accepted: true } : each)),
      }));
      const { seq } = came;
      if (seq === undefined) return void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
      return void client.setQueryData<SchemaSessionSnapshot>(keys.heinzel.session(sessionId), (record) => {
        const own = record && asked?.seq ? withAsked(record, { ...asked, seq: asked.seq }) : record;
        return own && withAsked(own, { id: request_id, text: message, at, seq });
      });
    }
    if (came.what === "kept") {
      forget(request_id);
      return void client.invalidateQueries({ queryKey: keys.heinzel.allKept });
    }
    update((kept) => ({
      meanwhile: without(kept.meanwhile, request_id),
      outbox: came.what === "lost" ? lost(kept, now) : refused(kept, now, came.reason),
    }));
    // The record says whether hz has them.
    if (came.what === "lost") await client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
  };
  /**
   * Stop was pressed: what waits now does not go, or begin a new answer, by itself. `later`: that answer has ended, and
   * what was sent after the Stop goes.
   */
  const hold = (later = false) =>
    update((now) => ({
      meanwhile: now.meanwhile?.map((each) => ({ ...each, held: true })),
      outbox: stoppedNow(now, later),
    }));
  /** `all`: by "Send now"; else by the next message, which takes along what waits since a Stop. */
  const release = (seen: Seen, all: boolean) =>
    update((now) => ({
      meanwhile: waiting.length ? waiting.map((each) => ({ ...each, held: false })) : undefined,
      outbox: released(
        now,
        seen,
        waiting.filter((each) => each.held).map((each) => each.request_id),
        all,
      ),
    }));
  const begin = useTurnAction(sessionId, "held");
  const [taking, setTaking] = useState(false);
  const [stuck, setStuck] = useState(false);
  /**
   * Words that wait are in the field again, with what went along, the newest first; those hz has or may have it leaves.
   * `id`: this message; else all that wait for the person.
   */
  const takeBack = async (id?: string): Promise<void> => {
    const action = begin();
    setTaking(true);
    setStuck(false);
    // First of all nothing sends it while hz is asked.
    if (id) update((now) => ({ outbox: heldBack(now, new Set([id])) }));
    const outbox = keptNow().outbox ?? [];
    const selected = id ? outbox : outbox.filter((each) => !possibleConfirmation(each));
    const back = [...waiting, ...selected].filter((each) => (id ? each.request_id === id : each.held));
    let asked = false;
    try {
      for (const each of back.reverse()) {
        const hzMayHave = (each.accepted || each.steers) && !each.refused;
        asked ||= !!hzMayHave;
        const ended = hzMayHave
          ? await leaveTurn(sessionId, each.request_id, each.accepted === true, action)
          : "unsent";
        if (!action.current()) return;
        if (ended === "running") throw new Error("It is being answered");
        const still = [...(keptNow().meanwhile ?? []), ...(keptNow().outbox ?? [])];
        // The record alone knows of some that wait since a Stop.
        if (!each.accepted && !still.some((other) => other.request_id === each.request_id)) continue;
        update((now) => ({
          ...(ended === "answered" ? {} : { ...givenBack(now, each), pending: now.pending }),
          meanwhile: without(now.meanwhile, each.request_id),
          outbox: without(now.outbox, each.request_id),
        }));
        if (ended !== "answered") giveBack(each);
      }
    } catch {
      if (action.current()) setStuck(true);
    } finally {
      action.finish();
      if (asked) await client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
      setTaking(false);
    }
  };
  const hear = (event: { event: string; data: unknown }) => {
    const id = heardIn(event);
    if (id === null) return;
    setHeard((now) => new Set([...now, id]));
    forget(id);
  };
  /** What stands under one of the person's messages because of when it was sent, or null. */
  const stateOf = (
    message: Pick<SchemaSessionMessage, "id">,
    messages: SchemaSessionMessage[],
  ): MessageStateKind | null => {
    if (heard.has(message.id) || messages.some((each) => each.took_in === message.id)) return "takenIn";
    const mine = waiting.find((each) => each.request_id === message.id);
    return mine ? (mine.held ? "held" : "meanwhile") : null;
  };
  const held = waiting.filter((each) => each.held);
  const next = waiting.find((each) => !each.held && each.accepted);
  return {
    held,
    hold,
    release,
    takeBack,
    taking,
    stuck,
    say,
    hear,
    forget,
    stateOf,
    flying,
    waiting,
    next: next ?? null,
  };
}
