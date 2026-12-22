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
