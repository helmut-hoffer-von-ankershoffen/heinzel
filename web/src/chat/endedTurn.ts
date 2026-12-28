// A turn has ended, and hz said so with the answer it recorded. The conversation shows that at once: nobody waits for
// the list to be read again, and the person's words never leave the screen in between.
import type { SchemaPointed, SchemaSessionMessage, SchemaSessionSnapshot, SchemaUserChatAnswer } from "@/api/client";
import type { Thing } from "@/chat/add/types";

/** What the person sent: `seq` is its place in the record, known when this window heard hz take it. */
export type Asked = { id: string; text: string; at: string; seq?: number; things?: Thing[]; pointed?: SchemaPointed[] };

/** The conversation with a message in it that hz has taken and not answered yet; its place is the record's. */
export function withAsked(now: SchemaSessionSnapshot, asked: Asked & { seq: number }): SchemaSessionSnapshot {
  const messages = now.messages ?? [];
  if (messages.some((message) => message.id === asked.id)) return now;
  return { ...now, messages: [...messages, waits(asked, asked.seq)].sort((a, b) => a.seq - b.seq) };
}

const waits = (asked: Asked, seq: number): SchemaSessionMessage => ({
  ...{ id: asked.id, text: asked.text, at: asked.at, seq },
  ...{ role: "user", status: "pending", origin: "web-session", changed: false, problem: "" },
  ...(asked.things?.length ? { things: asked.things } : {}),
  ...(asked.pointed?.length ? { pointed: asked.pointed } : {}),
});

/** The conversation with this turn in it: the question and its answer, each once and in the record's order. */
export function withTurn(
  now: SchemaSessionSnapshot,
  asked: Asked,
  answer: SchemaUserChatAnswer["message"],
  /** After a Stop: the words behind it that this window knows nobody has read. The first of them waits now. */
  behind: readonly { request_id: string }[] = [],
): SchemaSessionSnapshot {
  const messages = [...(now.messages ?? [])];
  if (!messages.some((message) => message.id === asked.id)) messages.push(waits(asked, asked.seq ?? answer.seq - 1));
  if (!messages.some((message) => message.id === answer.id)) messages.push(answer);
  const head = now.queue_head;
  const over = !!head && head.seq <= (messages.find((message) => message.id === asked.id)?.seq ?? 0);
  const first = messages.find((message) => behind.some((each) => each.request_id === message.id));
  return {
    ...now,
    // Something new was said: going back can't be undone any more.
    ...(now.rewound ? { rewound: { ...now.rewound, rewind_id: null } } : {}),
    messages: messages.sort((a, b) => a.seq - b.seq),
    // It waits no longer, nor does one before it: hz went past that and set it aside. Whether a later message waits, the
    // list says when it is read behind this.
    queue_head: over || !head ? (first ?? null) : head,
    set_aside: over && head.id !== asked.id ? [...(now.set_aside ?? []), head.id] : now.set_aside,
  };
}
