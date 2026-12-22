// Someone coming back to the app while its restart counts down. macOS lets a page nobody sees sleep, so the countdown can
// run out unseen; who comes back then must see it in full. Behind a locked screen and in a covered, minimised or closed
// window macOS reports the page as hidden, so there nobody arrives.

/** Awake, the page looks every 250 ms, hidden about once a second: a longer pause means it slept. */
const SLEPT_MS = 5_000;
const EVENTS = ["pointermove", "pointerdown", "wheel", "keydown", "focus"] as const;

export type Arrival = "none" | "seen" | "acted";

/**
 * `look` answers whether someone came since the look before: "acted" with a pointer, key or focus event, "seen" when
 * only the window came into view, or was in view as the page woke. The first act after a "seen" answers "acted" too,
 * later ones nothing. The first look counts as waking.
 */
export function watchArrivals(): { look: (now: number) => Arrival; stop: () => void } {
  let last: number | null = null;
  /** Why someone counts as here: the window is in view, or they acted in one that says it is hidden. */
  let here: "view" | "hidden" | null = null;
  let acted = false;
  /** Seen but not yet acting: the page mostly notices the window before the person's first move. */
  let silent = false;
  const act = () => {
    acted = true;
  };
  for (const name of EVENTS) window.addEventListener(name, act, { capture: true, passive: true });
  return {
    look: (now) => {
      const woke = last === null || now - last > SLEPT_MS;
      const visible = document.visibilityState === "visible";
      const by = acted;
      const before = woke ? null : here;
      last = now;
      acted = false;
      // Leaving the view (a lock, another window on top) ends it; an act while hidden holds until the page sleeps.
      here = visible ? "view" : by || before === "hidden" ? "hidden" : null;
      const came = here !== null && before === null;
      const first = by && (came || (silent && here !== null));
      silent = here !== null && !by && (came || silent);
      if (first) return "acted";
      return came ? "seen" : "none";
    },
    stop: () => {
      for (const name of EVENTS) window.removeEventListener(name, act, { capture: true });
    },
  };
}

const HIDDEN = "hz.update.hiddenSince";
/** Where the time is kept if the page may not store it. */
let hiddenHere: number | null = null;

function keepHidden(since: number | null): void {
  hiddenHere = since;
  try {
    if (since === null) sessionStorage.removeItem(HIDDEN);
    else sessionStorage.setItem(HIDDEN, String(since)); // the page reloads after an update of hz, unseen as well
  } catch {
    // remembered until the reload only
  }
}

function hiddenSince(): number | null {
  try {
    return Number(sessionStorage.getItem(HIDDEN)) || hiddenHere;
  } catch {
    return hiddenHere;
  }
}

/** Remember from now on since when nobody can see this page; returns how to stop. */
export function noticeHiding(): () => void {
  const look = () => {
    if (document.visibilityState === "visible") keepHidden(null);
    else if (hiddenSince() === null) keepHidden(Date.now());
  };
  look();
  document.addEventListener("visibilitychange", look);
  return () => document.removeEventListener("visibilitychange", look);
}

/** Someone acted in the window although it says that it is hidden: the time starts again. */
export function seenAgain(now: number): void {
  if (hiddenSince() !== null) keepHidden(now);
}

/** Whether nobody could see this page for `ms` without a break. */
export function unseenFor(ms: number, now: number): boolean {
  const since = hiddenSince();
  return document.visibilityState !== "visible" && since !== null && now - since >= ms;
}
