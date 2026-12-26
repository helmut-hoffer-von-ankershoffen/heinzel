// Pull to refresh: one finger that pulls the page down from its top. The whole gesture is here and knows nothing of what
// it starts. It listens on the page alone, only passively, so a scroll never waits for it, and it asks for measures
// once per touch, when the finger has shown that it goes down. The browser's own rubber band is off (index.css).

/** A finger that moved less than this has not said where it goes, in pixels. */
export const SLOP = 10;
/** How far the finger pulls, after that, until letting go refreshes. */
export const POINT = 110;
/** The sign comes at most this far out from under the header. */
export const REACH = 112;
/** A finger that rests this long before it moves presses long (marks text, opens a menu): no pull. */
export const HOLD_MS = 500;

/** Where the sign stands when the finger has pulled this far: it follows less and less. */
export const signAt = (pulled: number): number => (pulled <= 0 ? 0 : REACH * (1 - Math.exp(-pulled / 130)));

/** What the finger's first steps say: down is a pull, anything clearly else is not. Half sideways is not down. */
export function wayOf(dx: number, dy: number): "wait" | "down" | "other" {
  if (Math.max(Math.abs(dx), Math.abs(dy)) < SLOP) return "wait";
  return dy >= 1.5 * Math.abs(dx) ? "down" : "other";
}

/** What has a use of its own for a finger. */
const TAKEN = [
  "input:not([type=checkbox], [type=radio], [type=button], [type=submit])",
  "textarea",
  "select",
  '[contenteditable]:not([contenteditable="false"])',
  "canvas",
  "iframe",
  ".react-flow",
  ".xterm",
  "[role=slider]",
  "[role=separator]",
  "dialog",
  "[role=dialog]",
  "[role=menu]",
  "[role=listbox]",
].join(",");
/** What lies over the page: a sheet or dialog, and the picker of "Suggest a change". */
const OVER = 'dialog[open], [aria-modal="true"]:not(dialog), [data-point]';

/** Whether something between the finger and the page wants it: a control, a strip that goes sideways, a scrolled list. */
export function inTheWay(target: Element, region: Element): boolean {
  if (target.closest(TAKEN)) return true;
  for (let at: Element | null = target; at && at !== region; at = at.parentElement) {
    if (at.scrollTop > 0) return true;
    const { overflowX, touchAction } = getComputedStyle(at);
    if ((overflowX === "auto" || overflowX === "scroll") && at.scrollWidth > at.clientWidth + 1) return true;
    // An element that keeps the way down from the browser follows the finger itself, a plugin's too.
    if (touchAction && !/auto|manipulation|pan-y|pan-down/.test(touchAction)) return true;
  }
  return false;
}

type Pulls = {
  /** The page: a pull begins on it. */
  region: HTMLElement;
  /** What scrolls it: a pull begins only at its top. */
  box: HTMLElement;
  /** Whether a pull may begin now. */
  ready: () => boolean;
  /** The finger has pulled this far, in pixels. */
  onMove: (pulled: number) => void;
  /** The finger let go; `asked`: past the point. */
  onEnd: (asked: boolean) => void;
};

/** Follow the pulls of the page; returns what stops it. */
export function followPulls({ region, box, ready, onMove, onEnd }: Pulls): () => void {
  let from: { x: number; y: number; at: number; target: HTMLElement } | null = null;
  let pulled: number | null = null;
  let seen: Event | null = null;
  /** What the finger stands on, listened to while it pulls; never the page, whose own listeners stay. */
  let held: HTMLElement | null = null;
  const passive = { passive: true } as const;

  const finish = (asked: boolean) => {
    const pulling = pulled !== null;
    from = null;
    pulled = null;
    if (!pulling) return;
    held?.removeEventListener("touchmove", move);
    held?.removeEventListener("touchend", end);
    held?.removeEventListener("touchcancel", cancel);
    held = null;
    box.removeEventListener("scroll", scrolled);
    onEnd(asked);
  };
  const cancel = () => finish(false);
  const end = () => finish(pulled !== null && pulled >= POINT);
  // The finger went back up and the page goes with it: that is a scroll now.
  const scrolled = () => {
    if (box.scrollTop > 0) cancel();
  };
  const start = (event: TouchEvent) => {
    cancel();
    const finger = event.touches[0];
    if (event.touches.length !== 1 || !finger || !(event.target instanceof Element)) return;
    // Also a drawing (SVG); what is asked of it, every element can.
    const target = event.target as HTMLElement;
    from = { x: finger.clientX, y: finger.clientY, at: event.timeStamp, target };
  };
  const begins = (event: Event, { at, target }: NonNullable<typeof from>) =>
    !event.defaultPrevented &&
    event.timeStamp - at < HOLD_MS &&
    ready() &&
    box.scrollTop <= 0 &&
    (window.visualViewport?.scale ?? 1) <= 1.01 &&
    !document.querySelector(OVER) &&
    !inTheWay(target, region);
  const move = (event: TouchEvent) => {
    if (!from || event === seen) return;
    seen = event;
    const finger = event.touches[0];
    if (event.touches.length !== 1 || !finger) return cancel();
    const down = finger.clientY - from.y;
    if (pulled === null) {
      const way = wayOf(finger.clientX - from.x, down);
      if (way === "wait") return;
      if (way === "other" || !begins(event, from)) {
        from = null;
        return;
      }
      // What the finger stands on may be drawn anew while it pulls; its touches then come to the old element alone.
      held = from.target === region ? null : from.target;
      held?.addEventListener("touchmove", move, passive);
      held?.addEventListener("touchend", end, passive);
      held?.addEventListener("touchcancel", cancel, passive);
      box.addEventListener("scroll", scrolled, passive);
    }
    pulled = Math.max(0, down - SLOP);
    onMove(pulled);
  };

  region.addEventListener("touchstart", start, passive);
  region.addEventListener("touchmove", move, passive);
  region.addEventListener("touchend", end, passive);
  region.addEventListener("touchcancel", cancel, passive);
  return () => {
    cancel();
    region.removeEventListener("touchstart", start);
    region.removeEventListener("touchmove", move);
    region.removeEventListener("touchend", end);
    region.removeEventListener("touchcancel", cancel);
  };
}
