// The person takes the chat back to before one of their messages (ADR 0242): hz counts what came after no longer, and
// the words and files of that message stand in the message field again. One question first when more than that one
// exchange goes. Nothing is erased, so it can be undone until something new is written.
import { useRef, useState } from "react";
import { api, type SchemaSessionSnapshot } from "@/api/client";
import type { SchemaRewound } from "@/api/schema";
import type { DurableChat } from "@/chat/DurableSession";
import { givenBack, withoutWords } from "@/chat/durableDraft";
import { reasonOf } from "@/chat/failedTurn";
import { firstOf } from "@/chat/outbox";
import { sharedItem } from "@/chat/SharedMessage";
import { result } from "@/chat/sessionQuery";
import { t } from "@/i18n";

type Message = NonNullable<SchemaSessionSnapshot["messages"]>[number];
type Chat = Pick<
  DurableChat,
  | "answering"
  | "busy"
  | "composerInput"
  | "handedOver"
  | "meanwhile"
  | "outbox"
  | "ownWaits"
  | "pending"
  | "query"
  | "refreshConversation"
  | "sessionId"
  | "showEnd"
  | "things"
  | "updateComposer"
>;

const look = (session_id: string, message_id: string, more: { dry_run?: boolean; seen?: number }) =>
  result(api.POST("/heinzel/rewind-chat", { body: { session_id, message_id, dry_run: false, ...more } }));

export function useRewind(chat: Chat) {
  const { sessionId } = chat;
  const now = useRef(chat);
  now.current = chat;
  /** The question under a message: what would go. */
  const [asks, setAsks] = useState<{ id: string; goes: SchemaRewound } | null>(null);
  /** Why it did not go back, under the message it was pressed at, or under the talk after an Undo. */
  const [said, setSaid] = useState<{ id: string; text: string } | null>(null);
  /** What this window took back: how many messages, and what it put into the field. */
  const [went, setWent] = useState<SchemaRewound | null>(null);
  const [busy, setBusy] = useState(false);
  const running = useRef(false);

  /** One at a time; what goes wrong is said at `id`. */
  const alone = async (id: string, otherwise: string, act: () => Promise<void>) => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setSaid(null);
    try {
      await act();
    } catch (reason) {
      setAsks(null);
      setSaid({ id, text: reasonOf(reason) ?? otherwise });
    } finally {
      running.current = false;
      setBusy(false);
    }
  };
  const writeOn = () => requestAnimationFrame(() => now.current.composerInput.current?.focus());

  const goBack = async (message: Message, goes: SchemaRewound) => {
    const gone = await look(sessionId, message.id, { seen: goes.messages });
    const { updateComposer, things, showEnd, refreshConversation } = now.current;
    // What was shared came as a frame around somebody else's words: that is nothing to write on in.
    const back = sharedItem(message) ? { ...gone, text: "", pointed: [] } : gone;
    if (back.text || back.pointed?.length)
      updateComposer((draft) => {
        const { text, signs } = givenBack(draft, {
          request_id: message.id,
          message: back.text ?? "",
          pointed: back.pointed,
        });
        return { text, signs };
      });
    things.giveBack(back.things);
    setWent(back);
    setAsks(null);
    showEnd();
    await refreshConversation();
    writeOn();
  };

  const [stable] = useState(() => ({
    /** The press on Rewind under a message. */
    press: (message: Message) => {
      const { answering, busy: works, handedOver, meanwhile, outbox, ownWaits, pending } = now.current;
      const { id } = message;
      setAsks(null);
      if (pending && ownWaits === "failed") return setSaid({ id, text: t("rewind.failedFirst") });
      if (answering || works || handedOver || pending || meanwhile.waiting.length || firstOf(outbox))
        return setSaid({ id, text: t("rewind.stopFirst") });
      void alone(id, t("rewind.failed"), async () => {
        const goes = await look(sessionId, id, { dry_run: true });
        if (goes.exchanges > 1) setAsks({ id, goes });
        else await goBack(message, goes);
      });
    },
  }));
  /** The last time somebody went back, as long as it can be undone. */
  const last = chat.query.data?.rewound?.rewind_id ?? null;
  return {
    press: stable.press,
    asks,
    said,
    busy,
    last,
    /** How many messages went, when this window knows it. */
    messages: went && went.rewind_id === last ? went.messages : null,
    cancel: () => setAsks(null),
    yes: (message: Message) => {
      if (asks) void alone(message.id, t("rewind.failed"), () => goBack(message, asks.goes));
    },
    undo: () => {
      if (!last) return;
      void alone(last, t("rewind.undoFailed"), async () => {
        await result(api.POST("/heinzel/undo-rewind", { body: { session_id: sessionId, rewind_id: last } }));
        const { updateComposer, things, showEnd, refreshConversation } = now.current;
        // Its words stand in the talk again: they leave the field, unless the person has changed them there.
        if (went?.rewind_id === last) {
          updateComposer((draft) => ({ text: withoutWords(draft.text, went.text ?? "") }));
          things.leave(went.things);
        }
        setWent(null);
        showEnd();
        await refreshConversation();
        writeOn();
      });
    },
  };
}

export type Rewinding = ReturnType<typeof useRewind>;
