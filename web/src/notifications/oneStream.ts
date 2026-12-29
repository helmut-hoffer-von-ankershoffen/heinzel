// One notice stream for all windows of this browser (ADR 0255). A browser opens six connections to one hz: with a stream
// for each window, six windows leave none for a press. So the windows ask for one lock; whoever has it reads the stream
// and passes all that comes on to the others. When it closes, the browser gives the lock to the next one, and when it is
// frozen or its stream is dead, a window that hears nothing takes the lock from it.
//
// The lock and the channel are named after the sign-in, for a stream says what its reader may hear: a window that is
// signed in otherwise shares nothing. A page a Heinzel made has an origin of its own and can't hear the channel.
import { token } from "@/api/token";
import { follow, type StreamEvent } from "./stream";

/** The holder is alive as long as it says something: a ping of hz every two seconds, or that it opens a new stream. */
const HOLDER_SILENT_MS = 8_000;
/** The person has just come back to this window: whatever stopped while it was out of sight is found out at once. */
const FRONT_SILENT_MS = 3_000;
const LOOK_MS = 1_000;
/** So long the news are kept for a window that opens, and not more than so many of them. */
const RECENT_MS = 60_000;
const RECENT_MOST = 40;

type Passed =
  | { say: "event"; event: StreamEvent; to?: string }
  | { say: "ping"; number: number }
  | { say: "lost" }
  | { say: "here" }
  | { say: "hello"; from: string };

export type Hearing = {
  /** `mine`: this window reads the stream, so it alone pops up what shall be popped up. */
  event: (event: StreamEvent, mine: boolean) => void;
  heard: () => void;
  lost: () => void;
  /** Up to which number this window knows the news of the Heinzels. */
  number: () => number;
  /** Another window has heard more than this one: ask hz for what came in between. */
  missed: () => void;
};

/** A name that says nothing about the sign-in; null where this browser can't make one. */
export async function sharedName(value = token()): Promise<string | null> {
  if (!value || !globalThis.crypto?.subtle) return null;
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`hz.news ${value}`));
  return `hz.news.${[...new Uint8Array(digest).slice(0, 12)].map((byte) => byte.toString(16).padStart(2, "0")).join("")}`;
}

/** Follow the stream until `signal` aborts, with the other windows of this sign-in where the browser can. */
export async function followTogether(
  hearing: Hearing,
  { popups, signal }: { popups: boolean; signal: AbortSignal },
): Promise<void> {
  const locks = navigator.locks as LockManager | undefined;
  const name = locks && typeof BroadcastChannel !== "undefined" ? await sharedName() : null;
  if (signal.aborted) return;
  if (!locks || !name)
    return follow((event) => hearing.event(event, true), {
      popups,
      signal,
      since: hearing.number,
      heard: hearing.heard,
      lost: hearing.lost,
    });

  const me = crypto.randomUUID();
  const channel = new BroadcastChannel(name);
  const pass = (what: Passed) => channel.postMessage(what);
  /** While this window reads the stream: aborted as soon as it no longer does. */
  let reading: AbortSignal | null = null;
  const mine = () => reading !== null && !reading.aborted;
  let heardAt = Date.now();
  let latest: StreamEvent | null = null;
  /** The news of the last minute: the first reads of a window that opens now may be from before them. */
  let recent: { at: number; event: StreamEvent }[] = [];
  const isRecent = ({ at }: { at: number }) => Date.now() - at < RECENT_MS;
  let steal = false;
  let turn = new AbortController();

  channel.onmessage = ({ data }: MessageEvent<Passed>) => {
    if (data.say === "hello") {
      // It has just opened: it hears at once what a stream of its own would have begun with.
      if (mine())
        for (const event of [latest, { event: "update" } as const, ...recent.filter(isRecent).map((one) => one.event)])
          if (event) pass({ say: "event", event, to: data.from });
      return;
    }
    if (mine()) return; // the old holder's last words, while this one has begun already
    heardAt = Date.now();
    if (data.say === "lost") hearing.lost();
    if (data.say !== "event" && data.say !== "ping") return;
    hearing.heard();
    if (data.say === "event") {
      if (!data.to || data.to === me) hearing.event(data.event, false);
    } else if (hearing.number() && data.number > hearing.number()) hearing.missed();
  };

  const hold = async (line: AbortSignal) => {
    reading = line;
    pass({ say: "here" });
    // Between two streams it waits: whoever takes the lock, or closes this, need not wait with it.
    const over = new Promise<void>((resolve) => line.addEventListener("abort", () => resolve(), { once: true }));
    await Promise.race([
      over,
      follow(
        (event) => {
          if (event.event === "changed") latest = event;
          if (event.event === "heinzels")
            recent = [...recent.filter(isRecent).slice(1 - RECENT_MOST), { at: Date.now(), event }];
          pass({ say: "event", event });
          hearing.event(event, true);
        },
        {
          popups,
          signal: line,
          since: () => {
            pass({ say: "here" }); // it opens another one: hz may be away, but this window is not
            return hearing.number();
          },
          heard: () => {
            pass({ say: "ping", number: hearing.number() });
            hearing.heard();
          },
          lost: () => {
            pass({ say: "lost" });
            hearing.lost();
          },
        },
      ),
    ]);
    heardAt = Date.now();
  };

  const take = () => {
    if (mine()) return; // its own stream finds out by itself that it is dead
    heardAt = Date.now();
    steal = true;
    turn.abort();
  };
  const silence = () => Date.now() - heardAt;
  const look = setInterval(() => silence() > HOLDER_SILENT_MS && take(), LOOK_MS);
  const front = () => document.visibilityState === "visible" && silence() > FRONT_SILENT_MS && take();
  const stop = () => turn.abort();
  signal.addEventListener("abort", stop);
  document.addEventListener("visibilitychange", front);
  window.addEventListener("focus", front);

  pass({ say: "hello", from: me });
  let refused = false;
  while (!signal.aborted && !refused) {
    turn = new AbortController();
    const line = turn.signal;
    const how: LockOptions = steal ? { steal: true } : { signal: line };
    steal = false;
    try {
      await locks.request(name, how, async () => {
        await hold(line);
        refused = !line.aborted; // the sign-in counts no more: the screens say what to do
      });
    } catch {
      // Another window took the lock from this one, or this one gave up its place to take it. Or the page is on its way
      // out and gets no lock any more: asked for again at once, that went on for ever, and Safari never left the page.
      turn.abort(); // whoever lost the lock reads no more
      if (!steal && !signal.aborted) await new Promise((later) => setTimeout(later, LOOK_MS));
    }
  }
  clearInterval(look);
  signal.removeEventListener("abort", stop);
  document.removeEventListener("visibilitychange", front);
  window.removeEventListener("focus", front);
  channel.close();
}
