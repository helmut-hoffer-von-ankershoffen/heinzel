// The notice stream (ADR 0041): server-sent events read with `fetch`, because `EventSource` can't send the Bearer
// header and the token must never be in a URL. Reconnects with a growing delay; stops when its signal aborts.
import type { SchemaNotice } from "@/api/client";
import { token } from "@/api/token";
import { splash, unreachableError } from "@/splash/store";

export type StreamEvent =
  | { event: "notice"; notice: SchemaNotice }
  | { event: "changed"; latest: string | null }
  /** What the windows show of updates changed; also the first thing every stream says, so what was missed is asked. */
  | { event: "update" }
  /** Something about a Heinzel changed, wherever; `mark` is another one each time, and comes at the start as well. */
  | { event: "heinzels"; mark: string };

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
      else if (name === "update") events.push({ event: "update" });
      else if (name === "heinzels") events.push({ event: "heinzels", mark: String(value?.mark) });
    } catch {
      // A damaged event is skipped; the next `changed` brings the list up to date anyway.
    }
  }
  return { events, rest };
}

const MAX_DELAY = 30_000;

/**
 * Read the stream until `signal` aborts, calling `onEvent` for every event; `popups` claims the due notices. `heard` is
 * called for everything that comes, pings too, and `lost` when the stream broke or can't be opened. One that ended in
 * good order is opened again a second later, which is no loss.
 */
export async function follow(
  onEvent: (event: StreamEvent) => void,
  {
    popups,
    signal,
    heard = () => {},
    lost = () => {},
    wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  }: {
    popups: boolean;
    signal: AbortSignal;
    heard?: () => void;
    lost?: () => void;
    wait?: (ms: number) => Promise<unknown>;
  },
): Promise<void> {
  let delay = 1_000;
  let opened = false;
  while (!signal.aborted) {
    try {
      const url = `${window.location.origin}/api/system/notify/stream${popups ? "?popups=true" : ""}`;
      const value = token();
      const headers = { Accept: "text/event-stream", ...(value ? { Authorization: `Bearer ${value}` } : {}) };
      const response = await globalThis.fetch(new Request(url, { headers, signal, cache: "no-store" }));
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
            heard();
            const parsed = parseEvents(buffer + chunk);
            buffer = parsed.rest;
            for (const event of parsed.events) onEvent(event);
          }
        } finally {
          // A browser holds six connections to one hz: a line this page gave up must not keep one of them.
          void reader.cancel().catch(() => {});
        }
      } else lost();
    } catch {
      if (signal.aborted) return;
      lost();
      splash.send({ type: "suspect" }); // the stream broke: hz may be gone, and the splash checks
    }
    await wait(delay);
    delay = Math.min(delay * 2, MAX_DELAY);
  }
}
