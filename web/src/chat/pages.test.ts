import { describe, expect, it } from "vitest";
import { followed, MOST, renewed, type Stretch, shortened } from "./pages";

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

describe("a long way back", () => {
  const long = (from: number, to: number) =>
    ({
      ...renewed(null, { ...page(from, to), next_cursor: `after-${to}` }),
      messages: rows(from, to) as never,
    }) as Stretch;
  /** Read back page by page from message 1000, as somebody who scrolls up. */
  const readBack = (pages: number) => {
    let shown = renewed(null, page(951, 1000));
    for (let at = 1; at < pages; at++) {
      const older = long(951 - 50 * at, 1000 - 50 * at);
      shown = shortened({ ...followed(older, shown), earlier: older.earlier }, "earlier", () => true);
    }
    return shown;
  };

  it("keeps about 300 messages, and lets the newest go first", () => {
    const shown = readBack(9);
    expect([shown.messages.length, seqs(shown)[0], seqs(shown).at(-1)]).toEqual([MOST, 551, 850]);
    expect(shown.later).toBe("after-850");
    expect(shown.earlier).toBe("before-551");
    expect(readBack(6).later).toBeNull();
  });

  it("lets the oldest go for whoever reads down again", () => {
    const shown = shortened(followed(readBack(9), long(851, 900)), "later", () => true);
    expect([seqs(shown)[0], seqs(shown).at(-1), shown.earlier, shown.later]).toEqual([
      601,
      900,
      "before-601",
      "after-900",
    ]);
  });

  it("keeps everything while something there is marked or in sight", () => {
    const all = followed(long(1, 200), long(201, 400));
    expect(shortened(all, "earlier", () => false).messages).toHaveLength(400);
  });
});
