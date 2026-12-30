// Words sent while an answer is on its way (ADR 0157). hz takes them like any message, and the Heinzel reads them at
// its next step: the message says so, and then that it was read. When the answer needs no further step, the message
// gets an answer of its own as soon as that one is there, also after a reload. After a Stop it waits for the person.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ApiError, api } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaSessionMessage, SchemaSessionSnapshot } from "@/api/schema";
import { type DurableComposerState, type DurableRequest, withWords } from "@/chat/durableDraft";
import { type Asked, withAsked } from "@/chat/endedTurn";
import { leaveTurn, reasonOf } from "@/chat/failedTurn";
import type { MessageStateKind } from "@/chat/MessageState";
import { refused, without } from "@/chat/outbox";
import { result } from "@/chat/sessionQuery";
import { isKept } from "@/chat/there/readThere";
import { useTurnAction } from "@/chat/UncertainTurnRecovery";

type Update = (change: (now: DurableComposerState) => Partial<DurableComposerState>) => boolean;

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
  update: Update,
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
  const [flying, setFlying] = useState<ReadonlySet<string>>(new Set());
  const forget = (id: string) =>
    update((now) => {
      const left = (now.meanwhile ?? []).filter((each) => each.request_id !== id);
      return { meanwhile: left.length ? left : undefined };
    });
  const endedNow = (kept ?? []).find(ended)?.request_id;
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each message that the record says has its end
  useEffect(() => {
    if (endedNow) forget(endedNow);
  }, [endedNow]);
  /** The words that are on their way to hz: the next ones go behind them, however slow the line is. */
  const line = useRef<Promise<void>>(Promise.resolve());
  /** Whether hz has, or refused, each of the words this window sent before these. */
  const isNext = (id: string): boolean => {
    let next = true;
    update((now) => {
      const before = (now.meanwhile ?? []).slice(
        0,
        now.meanwhile?.findIndex((each) => each.request_id === id),
      );
      next = before.every((each) => each.accepted);
      return {};
    });
    return next;
  };
  /**
   * Hands the words to hz, out of the composer or of what waited. `before`: the message that is being answered, once hz
   * has it, for they come after it; false when it never got there. When hz refuses them they stay in the conversation
   * and say so: in the composer again they would run into what is being typed.
   */
  const say = async (given: DurableRequest, before: Promise<Asked | null | false>): Promise<void> => {
    const { request_id, message, at = "" } = given;
    const request: DurableRequest = { ...given, steers: true };
    const taken = update((now) => ({
      ...(now.outbox?.some((each) => each.request_id === request_id)
        ? { outbox: without(now, request_id) }
        : { text: "" }),
      meanwhile: [...(now.meanwhile ?? []), request],
    }));
    if (!taken) return;
    setFlying((now) => new Set([...now, request_id]));
    const ahead = line.current;
    let over = () => {};
    line.current = new Promise((done) => {
      over = done;
    });
    try {
      const asked = await before;
      await ahead;
      // One before these is not there: they stay, and go out behind it, each as the very same message.
      if (asked === false || !isNext(request_id)) return;
      const taken = await result(
        api.POST("/heinzel/chat", { body: { request_id, message, session_id: sessionId, when_busy: "steer" } }),
      );
      update((now) => ({
        meanwhile: now.meanwhile?.map((each) => (each.request_id === request_id ? { ...each, accepted: true } : each)),
      }));
      client.setQueryData<SchemaSessionSnapshot>(keys.heinzel.session(sessionId), (now) => {
        const own = now && asked?.seq ? withAsked(now, { ...asked, seq: asked.seq }) : now;
        return own && withAsked(own, { id: request_id, text: message, at, seq: taken.inbox_position });
      });
    } catch (reason) {
      // No word from hz: it may have them. They stay, and go out as the very same message once the answer is there.
      if (!(reason instanceof ApiError)) return;
      forget(request_id);
      if (isKept(reason)) return void client.invalidateQueries({ queryKey: keys.heinzel.allKept });
      update((now) => ({ outbox: refused(now, given, reasonOf(reason) ?? "") }));
    } finally {
      over();
      setFlying((now) => new Set([...now].filter((id) => id !== request_id)));
    }
  };
  /** Stop was pressed: what nobody has read yet does not begin a new answer by itself. */
  const hold = () => update((now) => ({ meanwhile: now.meanwhile?.map((each) => ({ ...each, held: true })) }));
  const release = () => update(() => ({ meanwhile: waiting.map((each) => ({ ...each, held: false })) }));
  const begin = useTurnAction(sessionId, "held");
  const [taking, setTaking] = useState(false);
  const [stuck, setStuck] = useState(false);
  /** The words that wait since a Stop are in the field again, and hz leaves the messages, the newest first. */
  const takeBack = async (): Promise<void> => {
    const action = begin();
    setTaking(true);
    setStuck(false);
    try {
      for (const each of waiting.filter(({ held }) => held).reverse()) {
        const ended = await leaveTurn(sessionId, each.request_id, each.accepted === true, action);
        if (!action.current()) return;
        if (ended === "running") throw new Error("It is being answered");
        forget(each.request_id);
        if (ended !== "answered") update((now) => ({ text: withWords(now.text, each.message) }));
      }
    } catch {
      if (action.current()) setStuck(true);
    } finally {
      action.finish();
      await client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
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
  const next = waiting.find((each) => !each.held);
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
    next: next && !flying.has(next.request_id) ? next : null,
  };
}
