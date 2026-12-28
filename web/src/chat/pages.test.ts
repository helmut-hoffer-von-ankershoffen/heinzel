import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { SchemaSessionSnapshot } from "@/api/client";
import { mockApi } from "@/test/render";
import { renewed, type Stretch, useConversationPages } from "./pages";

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

describe("a talk its person went back in", () => {
  const talk = (from: number, to: number, away?: string) =>
    ({
      session_id: "s1",
      ...page(from, to),
      ...(away ? { rewound: { rewind_id: null, away: [{ since: away, until: away }] } } : {}),
    }) as unknown as SchemaSessionSnapshot;
  const open = (newest: SchemaSessionSnapshot) =>
    renderHook(({ now }) => useConversationPages("s1", now, { current: null }), { initialProps: { now: newest } });

  it("leaves the place that was looked for, which may be gone", async () => {
    mockApi({ "/api/heinzel/session": () => talk(40, 44) });
    const { result, rerender } = open(talk(90, 99));
    act(() => result.current.jump("found"));
    await waitFor(() => expect(result.current.target).toBe(40));
    rerender({ now: talk(20, 29, "2026-11-14T09:00:00Z") });
    expect(result.current.atEnd).toBe(true);
    expect(result.current.messages[0]?.seq).toBe(20);
  });

  it("goes on reading back from what counts now, not from a page that was read before it went back", async () => {
    const waiting: (() => void)[] = [];
    const read: (string | null)[] = [];
    mockApi({
      "/api/heinzel/session": async (request: Request) => {
        read.push(new URL(request.url).searchParams.get("cursor"));
        const told = talk(80, 89);
        await new Promise<void>((done) => waiting.push(done));
        return told;
      },
    });
    const { result, rerender } = open(talk(90, 99));
    act(() => result.current.older?.());
    await waitFor(() => expect(waiting).toHaveLength(1));
    rerender({ now: talk(20, 29, "2026-11-14T09:00:00Z") });
    act(() => waiting[0]?.());
    await waitFor(() => expect(result.current.busy).toBe(false));
    act(() => result.current.older?.());
    await waitFor(() => expect(read).toEqual(["before-90", "before-20"]));
  });
});
