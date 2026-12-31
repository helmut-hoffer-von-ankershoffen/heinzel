// A stream that falls silent without closing, as after sleep or a change of network, is given up and opened anew.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { follow, SILENT_MS } from "./stream";

beforeEach(() => void vi.useFakeTimers());
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

type Line = { url: URL; say: (text: string) => void; end: () => void; gone: () => boolean };
/** Every stream that was opened, and what the test lets it say. */
function lines(): Line[] {
  const opened: Line[] = [];
  vi.stubGlobal("fetch", async (request: Request) => {
    let gone = false;
    let to!: ReadableStreamDefaultController<Uint8Array>;
    const body = new ReadableStream<Uint8Array>({
      start: (controller) => {
        to = controller;
      },
      cancel: () => {
        gone = true;
      },
    });
    request.signal.addEventListener("abort", () => {
      gone = true;
      to.error(request.signal.reason);
    });
    const say = (text: string) => to.enqueue(new TextEncoder().encode(text));
    opened.push({ url: new URL(request.url), say, end: () => to.close(), gone: () => gone });
    return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
  });
  return opened;
}
const news = (number: number) =>
  `event: heinzels\ndata: ${JSON.stringify({ number, all: false, heinzels: [], shared: [] })}\n\n`;

it("gives up a stream that says nothing for six seconds, and asks the next one for what came since", async () => {
  const opened = lines();
  const line = new AbortController();
  const [lost, heard] = [vi.fn(), vi.fn()];
  let number = 1000;
  const over = follow(
    (event) => {
      if (event.event === "heinzels") number = event.news.number;
    },
    { popups: true, signal: line.signal, since: () => number, lost, heard },
  );
  await vi.advanceTimersByTimeAsync(0);
  expect(opened[0]?.url.searchParams.get("since")).toBe("1000");
  opened[0]?.say(news(1007));
  await vi.advanceTimersByTimeAsync(SILENT_MS - 100);
  opened[0]?.say(": ping\n\n"); // a ping counts: it is alive
  await vi.advanceTimersByTimeAsync(SILENT_MS - 100);
  expect(opened).toHaveLength(1);
  await vi.advanceTimersByTimeAsync(200);
  expect(opened).toHaveLength(2);
  expect(opened[0]?.gone()).toBe(true); // it keeps none of the six lines a browser has
  expect(opened[1]?.url.searchParams.get("since")).toBe("1007");
  expect(lost).toHaveBeenCalledOnce();
  line.abort();
  await over;
});

it("asks less and less often while every new stream is silent, too", async () => {
  const opened = lines();
  const line = new AbortController();
  const over = follow(() => {}, { popups: false, signal: line.signal });
  await vi.advanceTimersByTimeAsync(6_000 + 12_000 + 24_000 + 24_000 + 10);
  expect(opened).toHaveLength(5);
  opened[4]?.say(": ping\n\n");
  await vi.advanceTimersByTimeAsync(SILENT_MS + 10);
  expect(opened).toHaveLength(6); // it spoke, so six seconds are enough again
  await vi.advanceTimersByTimeAsync(SILENT_MS + 10);
  expect(opened).toHaveLength(7); // also for the one after it
  line.abort();
  await over;
});

it("opens the next stream at once after one that ended in good order, and that is no loss", async () => {
  const opened = lines();
  const line = new AbortController();
  const lost = vi.fn();
  const wait = vi.fn(async () => {});
  const over = follow(() => {}, { popups: false, signal: line.signal, lost, wait });
  await vi.advanceTimersByTimeAsync(0);
  opened[0]?.say("event: again\ndata: {}\n\n");
  opened[0]?.end();
  await vi.advanceTimersByTimeAsync(10);
  expect(opened).toHaveLength(2);
  expect([lost.mock.calls.length, wait.mock.calls.length]).toEqual([0, 0]);
  line.abort();
  await over;
});

it("takes from hz where the news of a new page begin, and goes on from its own number", async () => {
  const opened = lines();
  const line = new AbortController();
  const since: number[] = [];
  const over = follow((event) => void (event.event === "heinzels" && since.push(event.since)), {
    popups: false,
    signal: line.signal,
  });
  await vi.advanceTimersByTimeAsync(0);
  const first = { number: 1005, since: 900, all: false, heinzels: [], shared: [] };
  opened[0]?.say(`event: heinzels\ndata: ${JSON.stringify(first)}\n\n`);
  opened[0]?.say(news(1009));
  await vi.advanceTimersByTimeAsync(0);
  expect(since).toEqual([900, 1005]);
  line.abort();
  await over;
});

it("cancels the reconnect timer when the window closes between streams", async () => {
  const opened = lines();
  const line = new AbortController();
  const over = follow(() => {}, { popups: false, signal: line.signal });
  await vi.advanceTimersByTimeAsync(0);
  opened[0]?.end();
  await vi.advanceTimersByTimeAsync(999);
  expect(opened).toHaveLength(1);
  expect(vi.getTimerCount()).toBe(1);
  line.abort();
  const remaining = vi.getTimerCount();
  await vi.advanceTimersByTimeAsync(1);
  await over;
  expect(remaining).toBe(0);
  expect(opened).toHaveLength(1);
});
