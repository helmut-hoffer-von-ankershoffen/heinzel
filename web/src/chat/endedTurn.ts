// A turn has ended, and hz said so with the answer it recorded. The conversation shows that at once: nobody waits for
// the list to be read again, and the person's words never leave the screen in between.
import type { SchemaSessionSnapshot, SchemaUserChatAnswer } from "@/api/client";

/** What the person sent: `seq` is its place in the record, known when this window heard hz take it. */
export type Asked = { id: string; text: string; at: string; seq?: number };

/** The conversation with this turn in it: the question and its answer, each once and in the record's order. */
export function withTurn(
  now: SchemaSessionSnapshot,
  asked: Asked,
  answer: SchemaUserChatAnswer["message"],
): SchemaSessionSnapshot {
  const messages = [...(now.messages ?? [])];
  if (!messages.some((message) => message.id === asked.id))
    messages.push({
      ...{ id: asked.id, text: asked.text, at: asked.at, seq: asked.seq ?? answer.seq - 1 },
      ...{ role: "user", status: "pending", origin: "web-session", changed: false, problem: "" },
    });
  if (!messages.some((message) => message.id === answer.id)) messages.push(answer);
  const head = now.queue_head;
  const over = !!head && head.seq <= (messages.find((message) => message.id === asked.id)?.seq ?? 0);
  return {
    ...now,
    messages: messages.sort((a, b) => a.seq - b.seq),
    // It waits no longer, nor does one before it: hz went past that and set it aside. Whether a later message waits, the
    // list says when it is read behind this.
    queue_head: over ? null : head,
    set_aside: over && head.id !== asked.id ? [...(now.set_aside ?? []), head.id] : now.set_aside,
  };
}
