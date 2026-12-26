// Something is pulled by hand, with a finger or the mouse. This tells a pull from a press, a scroll and marking text, and
// says which way it goes when it is let go; what moves is the caller's (pullAway.ts, layout/pulledPanels.ts). The axis is
// decided once: a gesture that began as a scroll, or in a strip that could still move, stays that until its end.
// Where a finger pulls, `touch-action` in index.css leaves the axis to it, or the browser takes the finger for itself.
import { FIELDS, FLICK, hasRoom, OWN_PULL, pressNothing, RECENT, scrolls, snaps, speedOf } from "./grabStrips";

/** Pixels a press may wander before it is a pull. */
const SLACK = 8;
/** Let go after this share of the way, and it goes; less, and it springs back. */
const ENOUGH = 1 / 3;
/** A throw may be short, but not shorter than this many pixels: a hand that jerks, or wanders as it presses, throws nothing. */
const THROWN = { finger: 24, mouse: 48 };
/** What opens over a card and may lie inside it in the page. */
const POPUPS = 'dialog, [role="dialog"], [role="menu"], [role="listbox"], .viewport-popover';

/** To the left or up, back to its place, to the right or down. */
export type Way = -1 | 0 | 1;

export type Pulled = {
  /** Sideways, or up and down. */
  axis?: "x" | "y";
  /** What it is: a sheet, or a card that goes away or only comes back. The mouse marks the words of the last and pulls none. */
  kind?: "sheet" | "away" | "back";
  /** Only what is pressed inside one of these takes hold; without it, everything does. */
  by?: string;
  /** What is there to be pressed and does not take hold. */
  leaves?: string;
  /** How long the whole way is, in pixels. */
  reach: () => number;
  /** A press: whatever still glides is put where it was going. */
  rest?: () => void;
  /** The pull begins, by the element that was pressed. */
  take?: (from: Element) => void;
  /** The pointer is this many pixels from where it was pressed. */
  follow: (by: number) => void;
  letGo: (way: Way) => void;
};

type Strip = { from: number; end: number };
type Pull = {
  id: number;
  x: number;
  y: number;
  by: number;
  /** How far it is across the way: a quick scroll that began sideways is no throw. */
  aside: number;
  from: Element;
  /** What was marked when a finger came down; null for the mouse. */
  marked: string | null;
  strips: Strip[];
  taken: boolean;
  trail: { x: number; at: number }[];
};

/**
 * Which way it goes: far enough, or thrown where `throws` lets it. Whatever else is quick springs back from anywhere: a
 * throw back to its place, and one flick too many at the end of a table that somebody reads.
 */
function wayOf(pull: { by: number; speed: number; reach: number; throws: boolean }): Way {
  const { by, speed, reach, throws } = pull;
  const way = Math.sign(by) as Way;
  if (Math.abs(speed) >= FLICK) return throws && Math.sign(speed) === way ? way : 0;
  return Math.abs(by) >= reach * ENOUGH ? way : 0;
}

const marks = () => String(getSelection() ?? "");

/** Let `on` be pulled; returns what stops it. */
export function pulls(on: HTMLElement, what: Pulled): () => void {
  const { axis = "x", kind, by: handles, leaves } = what;
  let pull: Pull | null = null;
  /** The mouse is down for a pull, whatever becomes of it: it marks no text. A double click does. */
  let quiet = false;
  let pulled = false;
  /** Hears the hand wherever it is, from the press to its end: a quick mouse is beside a thin row at once. */
  const hear = () => {
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", letGo);
    window.addEventListener("pointercancel", letGo);
    window.addEventListener("pointerdown", another, true);
  };
  const stopHearing = () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", letGo);
    window.removeEventListener("pointercancel", letGo);
    window.removeEventListener("pointerdown", another, true);
  };

  /** The strips under the pointer, which go first; null where something else has the press. */
  const under = (event: PointerEvent): Strip[] | null => {
    const mouse = event.pointerType === "mouse";
    const strips: Strip[] = [];
    let held = !handles;
    for (const node of event.composedPath()) {
      if (node === on) return held ? strips : null;
      if (!(node instanceof HTMLElement)) continue;
      const own = `${mouse ? OWN_PULL : FIELDS}, ${POPUPS}${leaves ? `, ${leaves}` : ""}`;
      // What keeps the finger for itself, such as the player's grip, is moved by its own hand.
      if (node.matches(own) || getComputedStyle(node).touchAction === "none") return null;
      if (handles && node.matches(handles)) held = true;
      // The mouse pulls only a strip of pages (grabStrips.ts); a finger scrolls whatever is too wide.
      if (axis === "x" && scrolls(node) && (!mouse || snaps(node)))
        strips.push({ from: node.scrollLeft, end: node.scrollWidth - node.clientWidth });
    }
    return null;
  };
  const press = (event: PointerEvent) => {
    // What is on its way out takes no hand any more.
    if (event.isPrimary === false || getComputedStyle(on).pointerEvents === "none") return;
    end(null); // the end of the last pull may not have been heard
    what.rest?.();
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const mouse = event.pointerType === "mouse";
    if (mouse && kind === "back") return;
    const strips = under(event);
    if (!strips) return;
    const { pointerId: id, clientX: x, clientY: y } = event;
    quiet = mouse;
    const at = { x: axis === "x" ? x : y, at: event.timeStamp };
    const from = event.target as Element;
    pull = { id, x, y, by: 0, aside: 0, from, marked: mouse ? null : marks(), strips, taken: false, trail: [at] };
    hear();
  };
  // The second press of a double click marks words; one right after a pull is the next pull.
  const again = (event: MouseEvent) => {
    if (event.detail > 1 && !pulled) {
      pull = null;
      quiet = false;
    } else if (quiet) getSelection()?.removeAllRanges();
    pulled = false;
  };
  const move = (event: PointerEvent) => {
    if (!pull || event.pointerId !== pull.id) return;
    if (!(event.buttons & 1)) return end(null); // the button came up where this window did not hear it
    const [across, down] = [event.clientX - pull.x, event.clientY - pull.y];
    const [along, aside] = axis === "x" ? [across, down] : [down, across];
    if (!pull.taken) {
      if (Math.max(Math.abs(along), Math.abs(aside)) < SLACK) return;
      const others =
        Math.abs(along) <= Math.abs(aside) ||
        pull.strips.some(({ from, end }) => hasRoom(from, end, along)) ||
        // A finger that was held on a word marks it, and then the words after it.
        (pull.marked !== null && marks() !== "" && marks() !== pull.marked);
      if (others) {
        pull = null;
        return;
      }
      pull.taken = true;
      pulled = true;
      getSelection()?.removeAllRanges();
      on.setPointerCapture?.(pull.id);
      on.dataset.pulled = "";
      what.take?.(pull.from);
    }
    const { trail } = pull;
    trail.push({ x: axis === "x" ? event.clientX : event.clientY, at: event.timeStamp });
    while (trail.length > 2 && event.timeStamp - (trail[1]?.at ?? 0) >= RECENT) trail.shift();
    pull.by = along;
    pull.aside = aside;
    what.follow(along);
  };
  /** The end of the gesture; `at` is when it was let go, null when somebody else took it. */
  const end = (at: number | null) => {
    const held = pull;
    pull = null;
    quiet = false;
    stopHearing();
    if (!held?.taken) return;
    delete on.dataset.pulled;
    pressNothing();
    if (at === null) return what.letGo(0);
    const { by, aside, strips, marked, trail } = held;
    const throws =
      strips.length === 0 &&
      Math.abs(by) > Math.abs(aside) &&
      Math.abs(by) >= (marked === null ? THROWN.mouse : THROWN.finger);
    // `speedOf` counts a pull to the left as forward.
    what.letGo(wayOf({ by, speed: -speedOf(trail, at), reach: what.reach(), throws }));
  };
  /** A second finger, wherever it comes down: two fingers zoom. */
  const another = (event: PointerEvent) => {
    if (event.isPrimary === false) end(null);
  };
  const letGo = (event: PointerEvent) => {
    if (pull && event.pointerId !== pull.id) return;
    end(event.type === "pointerup" ? event.timeStamp : null);
  };
  // A link, a picture or marked text would be dragged away instead.
  const drag = (event: DragEvent) => {
    if (pull) event.preventDefault();
  };
  const mark = (event: Event) => {
    if (quiet) event.preventDefault();
  };
  // Inside a box that scrolls the browser may still take the finger: not once the pull has it.
  const touch = (event: TouchEvent) => {
    if (pull?.taken && event.cancelable) event.preventDefault();
  };

  if (kind) on.dataset.pulls = kind;
  on.addEventListener("pointerdown", press);
  on.addEventListener("mousedown", again);
  on.addEventListener("dragstart", drag);
  on.addEventListener("selectstart", mark);
  on.addEventListener("touchmove", touch, { passive: false });
  return () => {
    end(null);
    if (kind) delete on.dataset.pulls;
    on.removeEventListener("pointerdown", press);
    on.removeEventListener("mousedown", again);
    on.removeEventListener("dragstart", drag);
    on.removeEventListener("selectstart", mark);
    on.removeEventListener("touchmove", touch);
  };
}
