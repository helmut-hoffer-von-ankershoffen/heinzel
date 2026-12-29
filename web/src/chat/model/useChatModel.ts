// What a chat runs on: its AI model and how hard that thinks, as hz says it, and the press that changes it for this chat.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { layOver, takeIn } from "@/api/overlay";
import type { SchemaChatModel, SchemaRanOn, SchemaSessionMessage, SchemaTalkOffer } from "@/api/schema";
import { useThere } from "@/api/there";
import { heinzelChanged } from "@/heinzel/changed";
import { usePress } from "@/heinzel/press";

/** What an answer runs on, in ready words. `effort` is null where the model takes none. */
export type RunsOn = SchemaRanOn;
export type EffortId = NonNullable<RunsOn["effort"]>;
export type ModelOffer = SchemaTalkOffer;
type ChatModelView = SchemaChatModel;
/** A model alone keeps the effort where it can; an empty one goes back to the usual. */
export type ModelChange = { model?: string; effort?: EffortId };

/** What it goes on with after a choice, until hz has said it: a model keeps the effort where it can. */
function chosen({ models, next, usual }: ChatModelView, { model, effort }: ModelChange): RunsOn | null {
  if (model === "") return usual;
  const offer = models.find((one) => one.model === (model ?? next?.model));
  if (!offer) return next;
  const can = offer.efforts.find((one) => one.effort === (effort ?? next?.effort));
  const thinks = can ?? offer.efforts.find((one) => one.effort === offer.usual_effort);
  return {
    model: offer.model,
    title: offer.title,
    effort: thinks?.effort ?? null,
    effort_title: thinks?.title ?? null,
  };
}

/** What the newest answer ran on; null for one from before hz wrote it down. */
const lastRan = (messages: readonly SchemaSessionMessage[]): RunsOn | null =>
  messages.findLast(({ role }) => role === "assistant")?.ran_on ?? null;

/** The model of a chat, the change of it, and whether its window is open. `answering`: an answer is being written. */
export function useChatModel(sessionId: string, messages: readonly SchemaSessionMessage[], answering: boolean) {
  const client = useQueryClient();
  const button = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const there = useThere(sessionId); // it is chosen where the Heinzel lives
  const read = useQuery({
    queryKey: keys.heinzel.chatModel(sessionId),
    queryFn: () => unwrap(api.GET("/heinzel/chat-model", { params: { query: { session_id: sessionId } } })),
    enabled: !there,
    retry: false,
  });
  // A Heinzel may have changed itself in its newest answer.
  const newest = messages.at(-1)?.id;
  const known = useRef(newest);
  useEffect(() => {
    if (known.current === newest) return;
    known.current = newest;
    void client.invalidateQueries({ queryKey: keys.heinzel.chatModel(sessionId) });
  }, [client, newest, sessionId]);
  // Chosen while an answer is written: that one stays on what it began with.
  const [during, setDuring] = useState(false);
  useEffect(() => {
    if (!answering) setDuring(false);
  }, [answering]);
  const key = keys.heinzel.chatModel(sessionId);
  // A model and an effort are two choices: the second does not take the place of the first.
  const change = usePress<ChatModelView, ModelChange>(
    sessionId,
    ({ model }) => (model === undefined ? "effort" : "model"),
    {
      send: (what) =>
        unwrap(
          api.POST("/heinzel/set-chat-model", {
            body: { session_id: sessionId, request_id: crypto.randomUUID(), ...what },
          }),
        ),
      shows: (what) => layOver<ChatModelView>(client, key, (now) => ({ ...now, next: chosen(now, what) })),
      takes: async (now) => {
        await takeIn(client, key, now);
        void client.invalidateQueries({ queryKey: keys.heinzel.inside.all(sessionId) });
        // Its room and who pays for the next question go with the model.
        void client.invalidateQueries({ queryKey: keys.heinzel.room.all(sessionId) });
        void heinzelChanged(client, [sessionId], [key]);
      },
      refused: () => client.invalidateQueries({ queryKey: keys.heinzel.chatModel(sessionId) }),
    },
  );
  const view = read.data ?? null;
  const next = view?.next ?? null;
  const last = lastRan(messages);
  const other = !!last && !!next && (last.model !== next.model || last.effort !== next.effort);
  return {
    view,
    /** There is something to choose from. */
    offers: !!view?.models.length,
    change,
    choose: (what: ModelChange) => {
      setDuring(answering);
      change.mutate(what);
    },
    /** The answer that is being written began before the choice. */
    during,
    /** What the talk goes on with, when the newest answer still ran on something else and somebody chose. */
    fromHere: other && (view?.chosen || change.isSuccess) ? next : null,
    open,
    button,
    toggle: () => setOpen((was) => !was),
    close: () => {
      setOpen(false);
      button.current?.focus();
    },
  };
}
export type ChatModel = ReturnType<typeof useChatModel>;
