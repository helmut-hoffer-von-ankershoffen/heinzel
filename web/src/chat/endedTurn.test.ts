import { describe, expect, it } from "vitest";
import type { SchemaSessionSnapshot } from "@/api/client";
import { withTurn } from "./endedTurn";

type Message = NonNullable<SchemaSessionSnapshot["messages"]>[number];
const at = "2026-12-26T07:00:00Z";
const line = (id: string, seq: number, role: "user" | "assistant"): Message => ({
  ...{ id, seq, role, text: id, at },
  ...{ status: "completed", origin: "web-session", changed: false, problem: "" },
});
const chat = (messages: Message[], more: Partial<SchemaSessionSnapshot> = {}) =>
  ({ session_id: "hz-1", messages, queue_head: null, ...more }) as SchemaSessionSnapshot;
const ids = (now: SchemaSessionSnapshot) => (now.messages ?? []).map((message) => message.id);

describe("the end of a turn", () => {
  it("shows the question and its answer in a list that was read before both", () => {
    const now = withTurn(chat([]), { id: "q", text: "Are you there?", at }, line("a", 3, "assistant"));
    expect(ids(now)).toEqual(["q", "a"]);
    expect(now.messages?.[0]).toMatchObject({ role: "user", text: "Are you there?", at, seq: 2 });
  });

  it("shows each of them once, in the record's order, and ends the wait", () => {
    const asked = line("q", 1, "user");
    const read = chat([asked, line("later", 9, "user")], { queue_head: asked });
    const answer = line("a", 4, "assistant");
    const now = withTurn(read, { id: "q", text: "q", at, seq: 1 }, answer);
    expect(ids(now)).toEqual(["q", "a", "later"]);
    expect(now.queue_head).toBeNull();
    expect(ids(withTurn(now, { id: "q", text: "q", at, seq: 1 }, answer))).toEqual(["q", "a", "later"]);
  });

  it("leaves the message it went past, and keeps waiting for a later one", () => {
    const cut = line("cut", 1, "user");
    const past = withTurn(
      chat([cut], { queue_head: cut }),
      { id: "q", text: "q", at, seq: 3 },
      line("a", 5, "assistant"),
    );
    expect([past.queue_head, past.set_aside]).toEqual([null, ["cut"]]);
    const later = line("later", 7, "user");
    const then = withTurn(
      chat([later], { queue_head: later }),
      { id: "q", text: "q", at, seq: 3 },
      line("a", 5, "assistant"),
    );
    expect([then.queue_head?.id, then.set_aside]).toEqual(["later", undefined]);
  });
});
