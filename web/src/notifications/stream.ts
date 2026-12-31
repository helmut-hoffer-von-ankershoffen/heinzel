// The notice stream (ADR 0041): server-sent events read with `fetch`, because `EventSource` can't send the Bearer
// header and the token must never be in a URL. Reconnects with a growing delay; stops when its signal aborts.
import type { SchemaNotice } from "@/api/client";
import { token } from "@/api/token";
import type { HeinzelNews } from "@/heinzel/news";
import { splash, unreachableError } from "@/splash/store";

export type StreamEvent =
  | { event: "notice"; notice: SchemaNotice }
  | { event: "changed"; latest: string | null }
  /** What the windows show of updates changed; also the first thing every stream says, so what was missed is asked. */
  | { event: "update" }
  /**
   * What changed of the Heinzels after the number `since`, and how each of them stands now (ADR 0255). A page that has no
   * number yet hears of the last minute, and hz says from which number on that is all; 0 when it can't say.
   */
  | { event: "heinzels"; news: HeinzelNews; since: number }
  /** The stream is old and ends in good order: the next one is opened at once. */
  | { event: "again" };

/** The events in a chunk of `text/event-stream`, and the unfinished rest to prepend to the next chunk. */
export function parseEvents(buffer: string): { events: StreamEvent[]; rest: string } {
  const blocks = buffer.split(/\r?\n\r?\n/);
  const rest = blocks.pop() ?? "";
  const events: StreamEvent[] = [];
  for (const block of blocks) {
    let name = "";
    const data: string[] = [];
    for (const line of block.split(/\r?\n/)) {
      if (line.startsWith("event:")) name = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (!data.length) continue;
    try {
      const value = JSON.parse(data.join("\n"));
      if (name === "notice") events.push({ event: "notice", notice: value as SchemaNotice });
      else if (name === "changed") events.push({ event: "changed", latest: (value?.latest as string | null) ?? null });
      else if (name === "update" || name === "again") events.push({ event: name });
      else if (name === "heinzels" && typeof value?.number === "number")
        events.push({ event: "heinzels", news: value as HeinzelNews, since: Number(value.since) || 0 });
    } catch {
      // A damaged event is skipped; the next `changed` brings the list up to date anyway.
    }
  }
  return { events, rest };
}

/** Closing the window ends a retry pause immediately, including when a lock was refused. */
export function waitToRetry(ms: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) return Promise.resolve();
  return new Promise((resolve) => {
    const finish = () => {
      clearTimeout(timer);
      signal.removeEventListener("abort", finish);
      resolve();
    };
    const timer = setTimeout(finish, ms);
    signal.addEventListener("abort", finish);
  });
}

const MAX_DELAY = 30_000;
/** hz says something every two seconds. A stream that is silent for longer is dead, whatever the browser thinks. */
export const SILENT_MS = 6_000;
/** While each new stream is silent as well, the computer is busy to its limit, and is not asked more often. */
const MAX_SILENT = 24_000;

/**
 * Read the stream until `signal` aborts, calling `onEvent` for every event; `popups` claims the due notices, and `since`
 * says which news of the Heinzels this page has. `heard` is called for everything that comes, pings too, and `lost` when
 * the stream broke, fell silent or can't be opened. One that ended in good order is opened again, which is no loss.
 */
export async function follow(
  onEvent: (event: StreamEvent) => void,
  {
    popups,
    signal,
    since = () => 0,
    heard = () => {},
    lost = () => {},
    wait = (ms) => waitToRetry(ms, signal),
  }: {
    popups: boolean;
    signal: AbortSignal;
    since?: () => number;
    heard?: () => void;
    lost?: () => void;
    wait?: (ms: number) => Promise<unknown>;
  },
): Promise<void> {
  let delay = 1_000;
  let opened = false;
  let patience = SILENT_MS;
  while (!signal.aborted) {
    const line = new AbortController();
    const close = () => line.abort();
    signal.addEventListener("abort", close);
    let silent = false;
    let spoke = false;
    let again = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const listen = () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        silent = true;
        line.abort();
      }, patience);
    };
    try {
      listen();
      let from = since();
      const asked = new URLSearchParams({ ...(popups && { popups: "true" }), ...(from && { since: String(from) }) });
      const url = `${window.location.origin}/api/system/notify/stream${asked.size ? `?${asked}` : ""}`;
      const value = token();
      const headers = { Accept: "text/event-stream", ...(value ? { Authorization: `Bearer ${value}` } : {}) };
      const response = await globalThis.fetch(new Request(url, { headers, signal: line.signal, cache: "no-store" }));
      if (response.status === 401 || response.status === 403) return lost(); // a stale token: the screens say what to do
      if (unreachableError({ status: response.status })) splash.send({ type: "suspect" }); // a proxy without hz
      if (response.ok && response.body) {
        // Open once more: hz ends the stream when it stops, and one that is back within a second fails no call. The
        // splash asks which hz it is.
        if (opened) splash.send({ type: "reopened" });
        opened = true;
        delay = 1_000;
        const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
        let buffer = "";
        try {
          for (;;) {
            const { value: chunk, done } = await reader.read();
            if (done) break;
            patience = SILENT_MS;
            spoke = true;
            listen();
            heard();
            const parsed = parseEvents(buffer + chunk);
            buffer = parsed.rest;
            for (const event of parsed.events) {
              if (event.event === "again") again = true;
              else if (event.event === "heinzels") {
                onEvent({ ...event, since: from || event.since });
                from = event.news.number;
              } else onEvent(event);
            }
          }
        } finally {
          // A browser holds six connections to one hz: a line this page gave up must not keep one of them.
          void reader.cancel().catch(() => {});
        }
      } else lost();
    } catch {
      if (signal.aborted) return;
      lost();
      if (!silent) splash.send({ type: "suspect" }); // the stream broke: hz may be gone, and the splash checks
    } finally {
      clearTimeout(timer);
      signal.removeEventListener("abort", close);
    }
    // One that spoke before it died says nothing about the next one.
    if (silent && !spoke) patience = Math.min(patience * 2, MAX_SILENT);
    if (again || silent) continue; // hz is there, or nobody knows: nothing is won by waiting
    await wait(delay);
    delay = Math.min(delay * 2, MAX_DELAY);
  }
}
