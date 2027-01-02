// One stream for all windows of a browser. Each `open` below is a window: they share the locks and the channel, as the
// windows of a browser do, and each new stream is counted.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { followTogether, type Hearing, sharedName } from "./oneStream";
import type { StreamEvent } from "./stream";

/** As in a browser: one holder at a time, the others wait in line, and `steal` takes it from the holder. */
class Locks {
  private held = new Map<string, { broken: (why: unknown) => void }>();
  private lines = new Map<string, { go: () => void }[]>();
  request(name: string, { steal, signal }: LockOptions, run: () => Promise<void>): Promise<void> {
    return new Promise((resolve, reject) => {
      const go = () => {
        const mine = { broken: reject };
        this.held.set(name, mine);
        void run()
          .then(resolve, reject)
          .finally(() => {
            if (this.held.get(name) !== mine) return;
            this.held.delete(name);
            this.lines.get(name)?.shift()?.go();
          });
      };
      if (steal) {
        this.held.get(name)?.broken(new DOMException("stolen", "AbortError"));
        go();
      } else if (this.held.has(name)) {
        const waits = { go };
        const line = this.lines.get(name) ?? [];
        this.lines.set(name, [...line, waits]);
        signal?.addEventListener("abort", () => {
          this.lines.set(
            name,
            (this.lines.get(name) ?? []).filter((one) => one !== waits),
          );
          reject(signal.reason);
        });
      } else go();
    });
  }
}

type Line = { since: string | null; bearer: string | null; say: (text: string) => void; gone: boolean };
let opened: Line[];
const windows: { line: AbortController; done: Promise<void> }[] = [];

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
  sessionStorage.setItem("hz.token", "test-token");
  opened = [];
  vi.stubGlobal("navigator", { ...navigator, locks: new Locks() });
  vi.stubGlobal("fetch", async (request: Request) => {
    let to!: ReadableStreamDefaultController<Uint8Array>;
    const body = new ReadableStream<Uint8Array>({
      start: (controller) => {
        to = controller;
      },
    });
    const line: Line = {
      since: new URL(request.url).searchParams.get("since"),
      bearer: request.headers.get("Authorization"),
      say: (text) => to.enqueue(new TextEncoder().encode(text)),
      gone: false,
    };
    request.signal.addEventListener("abort", () => {
      line.gone = true;
      to.error(request.signal.reason);
    });
    opened.push(line);
    return new Response(body);
  });
});
afterEach(async () => {
  const closing = windows.splice(0);
  for (const { line } of closing) line.abort();
  try {
    await Promise.all(closing.map(({ done }) => done));
  } finally {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  }
});

/** The channel and the streams are real, so what is on its way needs a moment. */
const settled = () => new Promise((done) => setTimeout(done, 30));
const news = (number: number) =>
  `event: heinzels\ndata: ${JSON.stringify({ number, all: false, heinzels: [], shared: [] })}\n\n`;

/** One window; `heard`: the numbers of the news it was told, and how often they came over its own stream. */
function start() {
  const line = new AbortController();
  const window_ = { heard: [] as number[], mine: 0, missed: 0, update: 0, number: 0, close: () => line.abort() };
  const hearing: Hearing = {
    event: (event: StreamEvent, mine) => {
      if (event.event === "update") window_.update += 1;
      if (event.event !== "heinzels") return;
      window_.heard.push(event.news.number);
      window_.number = event.news.number;
      if (mine) window_.mine += 1;
    },
    heard: () => {},
    lost: () => {},
    number: () => window_.number,
    missed: () => {
      window_.missed += 1;
    },
  };
  const done = followTogether(hearing, { popups: false, signal: line.signal });
  windows.push({ line, done });
  return window_;
}
// Only pass() advances the election clock. While waiting for real channel traffic, leave it where it is.
const poll = { interval: 0 };
async function open() {
  const previous = opened.length;
  const window_ = start();
  // A reader opens its own stream. A follower gets a targeted update in reply to its hello.
  await vi.waitUntil(() => opened.length > previous || window_.update > 0, poll);
  return window_;
}
const last = () => opened[opened.length - 1] as Line;
/** hz is silent, or a window is frozen, for so long. */
const pass = async (ms: number) => {
  for (let at = 0; at < ms; at += 1_000) {
    vi.advanceTimersByTime(1_000);
    await settled();
  }
};

it("opens one stream for eight windows, and all of them hear the news", async () => {
  const all = [];
  for (let each = 0; each < 8; each += 1) all.push(await open());
  expect(opened).toHaveLength(1);
  last().say(news(1001));
  await settled();
  expect(all.map(({ heard }) => heard)).toEqual(Array(8).fill([1001]));
  expect(all.reduce((sum, { mine }) => sum + mine, 0)).toBe(1); // one of them pops up what shall be popped up
});

it("goes on with the next window when the one that reads is closed, from where the news stand", async () => {
  const [first, second] = [await open(), await open()];
  last().say(news(1001));
  await settled();
  first.close();
  await settled();
  expect(opened.map(({ since, gone }) => [since, gone])).toEqual([
    [null, true],
    ["1001", false],
  ]);
  last().say(news(1002));
  await settled();
  expect([first.heard, second.heard]).toEqual([[1001], [1001, 1002]]);
});

it("takes over from a window that says nothing any more", async () => {
  const [frozen, second] = [await open(), await open()];
  last().say(news(1001));
  await settled();
  await pass(6_000);
  expect(opened).toHaveLength(1); // a stream that hz pings may be late, too
  await pass(4_000);
  expect(opened).toHaveLength(2);
  expect(opened[0]?.gone).toBe(true); // it is never held twice
  last().say(news(1002));
  await settled();
  expect(second.heard).toEqual([1001, 1002]);
  expect(frozen.heard).toEqual([1001, 1002]); // and the other one hears again as soon as it wakes
});

it("takes over sooner in the window the person comes back to", async () => {
  await open();
  await open();
  await pass(4_000);
  expect(opened).toHaveLength(1);
  window.dispatchEvent(new Event("focus"));
  await settled();
  expect(opened).toHaveLength(2);
});

it("tells a window that opens later what a stream of its own would have begun with, and only that one", async () => {
  const first = await open();
  last().say(`event: update\ndata: {}\n\n`);
  await expect.poll(() => first.update, poll).toBe(1);
  const second = await open();
  expect([first.update, second.update]).toEqual([1, 1]);
  const third = await open();
  // Only another follower could hear a replay sent to everyone. Wait for the next broadcast on both channels.
  last().say(news(1001));
  await expect.poll(() => [second.heard, third.heard], poll).toEqual([[1001], [1001]]);
  expect([first.update, second.update, third.update]).toEqual([1, 1, 1]);
});

it("lets a window ask for what it missed when the others have heard more", async () => {
  const [, second] = [await open(), await open()];
  last().say(news(1005));
  await settled();
  second.number = 1003; // as after a while in which its messages were dropped
  last().say(": ping\n\n");
  await settled();
  expect(second.missed).toBe(1);
});

it("doesn't ask again and again for a lock that a page on its way out never gets", async () => {
  vi.useFakeTimers();
  let asked = 0;
  let attempted = () => {};
  const first = new Promise<void>((resolve) => {
    attempted = resolve;
  });
  const refuses = () => {
    asked += 1;
    attempted();
    // As Safari does once a page is left. After twenty it only waits, or this test would never end without the pause.
    return asked > 20 ? new Promise(() => {}) : Promise.reject(new DOMException("gone", "InvalidStateError"));
  };
  vi.stubGlobal("navigator", { ...navigator, locks: { request: refuses } });
  const page = start();
  await first;
  await vi.advanceTimersByTimeAsync(999);
  expect(asked).toBe(1);
  await vi.advanceTimersByTimeAsync(1);
  expect(asked).toBe(2);
  // A window can close during the pause after a refused lock. Cleanup must finish before the next retry.
  page.close();
  await vi.advanceTimersByTimeAsync(0);
  const remaining = vi.getTimerCount();
  await vi.advanceTimersByTimeAsync(1_000);
  expect(remaining).toBe(0);
  expect(asked).toBe(2);
});

it("shares nothing between two sign-ins", async () => {
  const [owner, guest] = [await sharedName("one"), await sharedName("two")];
  expect(owner).not.toBe(guest);
  expect(owner).not.toContain("one");
  await open();
  sessionStorage.setItem("hz.token", "another-token");
  const other = await open();
  expect(opened.map(({ bearer }) => bearer)).toEqual(["Bearer test-token", "Bearer another-token"]);
  opened[0]?.say(news(1001));
  await settled();
  expect(other.heard).toEqual([]);
});

it("opens a stream for each window where a browser has no locks", async () => {
  vi.stubGlobal("navigator", { ...navigator, locks: undefined });
  await open();
  await open();
  expect(opened).toHaveLength(2);
});

it("tells a window that opens the news of the last minute, for its first reads may be from before", async () => {
  const first = await open();
  last().say(news(1001));
  await expect.poll(() => first.heard, poll).toEqual([1001]);
  await pass(5_000);
  last().say(news(1002));
  await expect.poll(() => first.heard, poll).toEqual([1001, 1002]);
  const second = await open();
  await expect
    .poll(() => [first.heard, second.heard], poll)
    .toEqual([
      [1001, 1002],
      [1001, 1002],
    ]);
});
