import { useSyncExternalStore } from "react";

// The minute now, for every time on the page that shows no seconds: one timer for all of them, which wakes at the next
// full minute and rests while the page is hidden or nothing shows a time. A timer stands still while the computer
// sleeps and knows nothing of a clock that is set, so it looks at the clock every few seconds; only a new minute draws.
const MINUTE = 60_000;
const LOOK = 5_000;
const watchers = new Set<() => void>();
let timer: ReturnType<typeof setTimeout> | undefined;

const tick = () => {
  clearTimeout(timer);
  timer = undefined;
  for (const changed of watchers) changed();
  if (watchers.size && document.visibilityState !== "hidden")
    timer = setTimeout(tick, Math.min(LOOK, MINUTE - (Date.now() % MINUTE)));
};

function watch(changed: () => void): () => void {
  watchers.add(changed);
  if (watchers.size === 1) {
    document.addEventListener("visibilitychange", tick);
    tick();
  }
  return () => {
    watchers.delete(changed);
    if (watchers.size) return;
    document.removeEventListener("visibilitychange", tick);
    clearTimeout(timer);
    timer = undefined;
  };
}

const minute = () => Math.floor(Date.now() / MINUTE);

/** The start of the minute it is now; draws again when the next one begins, and when a hidden page is seen again. */
export function useMinute(): Date {
  return new Date(useSyncExternalStore(watch, minute) * MINUTE);
}
