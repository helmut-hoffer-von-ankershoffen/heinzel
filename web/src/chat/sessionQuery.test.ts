// The conversation read anew keeps what is as it was, and never loses an answer that is there already.
import { expect, it } from "vitest";
import type { SchemaSessionMessage, SchemaSessionSnapshot } from "@/api/client";
import { sharedSession } from "./sessionQuery";

const message = (id: string, seq: number, role: "user" | "assistant" = "user") =>
  ({ id, seq, role, text: id, status: "completed", at: "2026-03-04T06:25:00Z" }) as SchemaSessionMessage;
const read = (last_seq: number, ...messages: SchemaSessionMessage[]) =>
  ({ session_id: "hz-1", name: "Helmi", last_seq, messages }) as unknown as SchemaSessionSnapshot;

it("keeps an answer that has just ended when a read from before it comes late", () => {
  const shown = read(4, message("m1", 3), message("m2", 9, "assistant")); // put there as the turn ended
  expect(sharedSession(shown, read(5, message("m1", 3)))).toBe(shown);
  const after = sharedSession(shown, read(9, message("m1", 3), message("m2", 9, "assistant"))) as SchemaSessionSnapshot;
  expect(after.last_seq).toBe(9);
  expect(after.messages).toBe(shown.messages); // and nothing draws them again
});

it("lets messages go that are no longer on the newest page", () => {
  const shown = read(9, message("m1", 3), message("m2", 9));
  const now = sharedSession(shown, read(12, message("m2", 9), message("m3", 12))) as SchemaSessionSnapshot;
  expect(now.messages?.map(({ id }) => id)).toEqual(["m2", "m3"]);
});
