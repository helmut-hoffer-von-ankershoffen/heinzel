import { describe, expect, it } from "vitest";
import { renewed, type Stretch } from "./pages";

const row = (seq: number, status = "completed") => ({
  id: `m${seq}`,
  seq,
  role: "user" as const,
  text: `${seq}`,
  status,
});
const rows = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, at) => row(from + at));
const page = (from: number, to: number, left: string[] = []) => ({
  messages: rows(from, to) as never,
  set_aside: left,
  earlier_cursor: from > 1 ? `before-${from}` : null,
  next_cursor: null,
});
const seqs = (shown: Stretch) => shown.messages.map((message) => message.seq);

describe("the newest messages, told again", () => {
  it("stand behind what was read back, each once, and what fell off hz's page stays", () => {
    const opened = renewed(null, page(3, 6, ["m3"]));
    const later = renewed(opened, page(5, 8, ["m7"]));
    expect(seqs(later)).toEqual([3, 4, 5, 6, 7, 8]);
    expect(later.left).toEqual(["m3", "m7"]);
    expect(later.earlier).toBe("before-3");
  });

  it("start over when messages between the two were never read", () => {
    const later = renewed(renewed(null, page(3, 6)), page(20, 24));
    expect(seqs(later)).toEqual([20, 21, 22, 23, 24]);
    expect(later.earlier).toBe("before-20");
  });

  it("start over when hz holds fewer than before, as after its record was cleared", () => {
    expect(seqs(renewed(renewed(null, page(3, 6)), page(1, 2)))).toEqual([1, 2]);
    expect(seqs(renewed(renewed(null, page(3, 6)), { ...page(1, 1), messages: [] }))).toEqual([]);
  });

  it("carry the newer state of a message that is in both", () => {
    const newer = { ...page(2, 2), messages: [row(2, "failed")] as never };
    expect(renewed(renewed(null, page(1, 2)), newer).messages.map((message) => message.status)).toEqual([
      "completed",
      "failed",
    ]);
  });
});
