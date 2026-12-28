// A strip of pages can be grabbed with the mouse and moved, as a finger does: press, pull, let go, and it settles on a
// page. A strip is any row that scrolls sideways and snaps, so the cards of hz and those of every plugin behave alike.
// Fingers and trackpads scroll by themselves and are left alone. A press without a pull is still a click, an upward
// pull still marks text, and so does a double click.

/** Pixels a press may wander before it is a pull. */
export const SLACK = 5;
/** Let go after this share of a page, and the next page comes; less, and it springs back. */
const ENOUGH = 0.15;
/** Pixels per millisecond that count as a flick: a short, quick pull turns the page too. */
export const FLICK = 0.35;
/** A pointer that rested this long before it let go did not flick. */
const RESTED = 80;
/** The speed is that of the last this many milliseconds: one late event on a busy computer must not hide a flick. */
export const RECENT = 100;
/** The longest a page may take to settle before the strip snaps by itself again. */
const SETTLE = 700;
/** What takes a pull for itself, by finger and by mouse. */
export const FIELDS =
  'input, textarea, select, canvas, [contenteditable]:not([contenteditable="false"]), [role="slider"], [role="scrollbar"], [role="separator"]';
/** What takes a pull of the mouse for itself; a finger drags only what it was held on for a while. */
export const OWN_PULL = `${FIELDS}, [draggable="true"]`;

/** What is there to be pressed: a card is not pulled by it. */
export const CONTROLS =
  'a[href], button, summary, label, [role="button"], [role="link"], [role="tab"], [role="checkbox"], [role="switch"], [role="option"], [role="menuitem"]';

/** What the mouse pulls whole (lib/pull.ts): a card that would only come back leaves it to the words. */
const MOUSE_PULLS = '[data-pulls]:not([data-pulls="back"])';

/** What a pull sets on the strip, and gives back as it was: a plugin's strip may set its snapping itself. */
const HELD = {
  "scroll-snap-type": "none",
  "scroll-behavior": "auto",
  "user-select": "none",
  "-webkit-user-select": "none",
  cursor: "grabbing",
};

type Pull = {
  strip: HTMLElement;
  id: number;
  /** Where the pointer and the strip were at the press. */
  x: number;
  y: number;
  from: number;
  /** Where the pointer has put the strip, within its ends. */
  to: number;
  taken: boolean;
  /** It lies in a card that the mouse pulls, too: at its end the strip passes the pull on. */
  passes: boolean;
  /** The strip's own values of `HELD`. */
  own: [name: string, value: string][];
  /** Where the pointer was lately, oldest first, for the speed at the end. */
  trail: { x: number; at: number }[];
};

/** Pixels the strip moved per millisecond lately; none when the pointer rested before it let go at `now`. */
export function speedOf(trail: Pull["trail"], now: number): number {
  const [first, last] = [trail[0], trail.at(-1)];
  if (!first || !last || first === last || now - last.at > RESTED) return 0;
  // WebKit counts whole milliseconds: the quickest flick starts and ends in the same one.
  return (first.x - last.x) / Math.max(1, last.at - first.at);
}

/** Whether it scrolls sideways. */
export const scrolls = (element: HTMLElement) =>
  element.scrollWidth > element.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(element).overflowX);

/** Whether it settles on pages, so that the mouse can pull it. */
export const snaps = (element: HTMLElement) => getComputedStyle(element).scrollSnapType.startsWith("x");

/** Whether a strip that stands at `from` can still go along with a pull, to the left when `by` is negative. */
export const hasRoom = (from: number, end: number, by: number) => (by < 0 ? from < end - 1 : from > 1);

/** The strip a press would pull, unless something in between takes the pull for itself. */
function stripAt(event: PointerEvent): HTMLElement | null {
  for (const node of event.composedPath()) {
    if (!(node instanceof HTMLElement)) continue;
    if (node.matches(OWN_PULL)) return null;
    if (scrolls(node)) return snaps(node) ? node : null;
  }
  return null;
}

/** The click that ends a pull presses nothing. */
export function pressNothing(): void {
  const swallow = (click: MouseEvent) => {
    click.preventDefault();
    click.stopPropagation();
  };
  window.addEventListener("click", swallow, { capture: true, once: true });
  setTimeout(() => window.removeEventListener("click", swallow, true));
}

/** Where each page of the strip starts, as scroll positions. */
function pages(strip: HTMLElement): number[] {
  const left = strip.getBoundingClientRect().left - strip.scrollLeft;
  const end = strip.scrollWidth - strip.clientWidth;
  return [...strip.children].map((page) => Math.max(0, Math.min(end, page.getBoundingClientRect().left - left)));
}

const nearest = (places: number[], to: number) =>
  places.reduce((best, place) => (Math.abs(place - to) < Math.abs(best - to) ? place : best), places[0] ?? to);

/** The page to settle on: the next one in the direction of a pull that was long or quick enough, else the nearest. */
export function settlesOn(places: number[], pull: { from: number; to: number; speed: number; width: number }): number {
  const { from, to, speed, width } = pull;
  const start = nearest(places, from);
  const close = nearest(places, to);
  const flicked = Math.abs(speed) >= FLICK && Math.sign(speed) === Math.sign(to - from);
  if (close !== start || (Math.abs(to - from) < width * ENOUGH && !flicked)) return close;
  const ahead = places.filter((place) => (to > from ? place > start : place < start));
  return ahead.length ? nearest(ahead, start) : start;
}

/** Start it once per window; returns what stops it. */
export function grabStrips(): () => void {
  let pull: Pull | null = null;
  let settle: (() => void) | null = null;

  // Whatever the person does next finds the strip at rest on its page.
  const finish = () => settle?.();
  const press = (event: PointerEvent) => {
    pull = null;
    finish();
    if (event.pointerType !== "mouse" || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const strip = stripAt(event);
    if (!strip) return;
    pull = {
      strip,
      id: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      from: strip.scrollLeft,
      to: strip.scrollLeft,
      taken: false,
      passes: Boolean(strip.closest(MOUSE_PULLS)) && !(event.target as Element).closest(CONTROLS),
      own: [],
      trail: [{ x: event.clientX, at: event.timeStamp }],
    };
  };
  // The second press of a double click marks words; one right after a pull is the next pull.
  let pulled = false;
  const again = (event: MouseEvent) => {
    if (event.detail > 1 && !pulled) pull = null;
    pulled = false;
  };
  const take = (held: Pull) => {
    held.taken = true;
    pulled = true;
    const { style } = held.strip;
    held.own = Object.keys(HELD).map((name) => [name, style.getPropertyValue(name)]);
    for (const [name, value] of Object.entries(HELD)) style.setProperty(name, value);
    getSelection()?.removeAllRanges();
    held.strip.setPointerCapture?.(held.id);
  };
  const move = (event: PointerEvent) => {
    if (!pull || event.pointerId !== pull.id) return;
    if (!(event.buttons & 1)) return letGo(event); // the button came up where this window did not hear it
    const across = event.clientX - pull.x;
    if (!pull.taken) {
      if (Math.max(Math.abs(across), Math.abs(event.clientY - pull.y)) < SLACK) return;
      const up = Math.abs(across) <= Math.abs(event.clientY - pull.y);
      const { strip, from, passes } = pull;
      if (up || (passes && !hasRoom(from, strip.scrollWidth - strip.clientWidth, across))) {
        pull = null;
        return;
      }
      take(pull);
    }
    const { trail } = pull;
    trail.push({ x: event.clientX, at: event.timeStamp });
    while (trail.length > 2 && event.timeStamp - (trail[1]?.at ?? 0) >= RECENT) trail.shift();
    const end = pull.strip.scrollWidth - pull.strip.clientWidth;
    pull.to = Math.max(0, Math.min(end, pull.from - across));
    pull.strip.scrollLeft = pull.to;
  };
  const letGo = (event: PointerEvent) => {
    const held = pull;
    if (!held || event.pointerId !== held.id) return;
    pull = null;
    if (!held.taken) return;
    const { strip, from, to } = held;
    strip.scrollLeft = to;
    if (strip.hasPointerCapture?.(held.id)) strip.releasePointerCapture(held.id);
    pressNothing();
    const speed = speedOf(held.trail, event.timeStamp);
    const places = pages(strip);
    const goal = settlesOn(places, { from, to, speed, width: strip.clientWidth });
    const arrived = () => {
      if (Math.abs(strip.scrollLeft - goal) < 1) settle?.();
    };
    // While it glides the strip must not snap: it would jump there, or back when a busy computer glides late.
    const timer = setTimeout(finish, SETTLE);
    settle = () => {
      settle = null;
      clearTimeout(timer);
      strip.removeEventListener("scroll", arrived);
      if (Math.abs(strip.scrollLeft - goal) >= 1) strip.scrollTo({ left: goal, behavior: "auto" });
      for (const [name, value] of held.own) strip.style.setProperty(name, value); // an empty value removes it
    };
    strip.addEventListener("scroll", arrived);
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    strip.scrollTo({ left: goal, behavior: still ? "auto" : "smooth" });
    arrived();
  };
  // A link, a picture or marked text would be dragged away instead.
  const drag = (event: DragEvent) => {
    if (pull) event.preventDefault();
  };
  // WebKit takes a pull for marking text: once the pointer is beside the strip, it scrolls the strip by itself, back
  // against the pull. This runs before the strip's own listeners and before anything is painted.
  const hold = () => {
    if (pull?.taken && Math.abs(pull.strip.scrollLeft - pull.to) >= 1) pull.strip.scrollLeft = pull.to;
  };

  window.addEventListener("pointerdown", press, true);
  window.addEventListener("mousedown", again, true);
  window.addEventListener("pointermove", move, true);
  window.addEventListener("pointerup", letGo, true);
  window.addEventListener("pointercancel", letGo, true);
  window.addEventListener("dragstart", drag, true);
  window.addEventListener("scroll", hold, true);
  window.addEventListener("wheel", finish, { capture: true, passive: true });
  window.addEventListener("keydown", finish, true);
  return () => {
    finish();
    window.removeEventListener("pointerdown", press, true);
    window.removeEventListener("mousedown", again, true);
    window.removeEventListener("pointermove", move, true);
    window.removeEventListener("pointerup", letGo, true);
    window.removeEventListener("pointercancel", letGo, true);
    window.removeEventListener("dragstart", drag, true);
    window.removeEventListener("scroll", hold, true);
    window.removeEventListener("wheel", finish, true);
    window.removeEventListener("keydown", finish, true);
  };
}
