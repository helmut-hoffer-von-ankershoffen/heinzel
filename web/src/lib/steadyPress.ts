/**
 * A button of a card that asks for something takes no press right after it came or moved by itself: a finger on its way
 * down meets the words it was sent for, or nothing. Another question that comes, an answer that grows above, or a list
 * that goes to its end can each put a "yes" where something else was. What the person scrolls themselves is no surprise,
 * and a key or a screen reader presses the button it stands on, wherever that is: both always count.
 *
 * A button that rests looks like it (`RESTS`, in `index.css`), so nobody presses one and waits for what never comes.
 */

/** What waits for the person's answer now. */
export const ASKS = "[data-asks-you]";
/** A card that waits for the person's answer, or will again: a letter that is being written anew. */
export const CARD_THAT_ASKS = `${ASKS},[data-card]`;

/** How long a button rests: long enough to see that something moved. */
export const RESTS_MS = 500;
/** On a button as long as it takes no press. */
export const RESTS = "data-rests";
/** How often the buttons are looked at while there are any. */
export const LOOK_MS = 100;
/** How far a button may shift and still be under the same finger. */
const SLIP = 8;
/** How long a scroll goes on after the person's last push. */
const COASTS_MS = 1000;

/** `came`: when it was first seen; `since`: when it last moved by itself. */
type Place = { left: number; top: number; inside: number; came: number; since: number };

/** The list a button scrolls in; the page itself when there is none. */
function scrollerOf(button: Element): Element | null {
  for (let each = button.parentElement; each; each = each.parentElement)
    if (/auto|scroll/.test(getComputedStyle(each).overflowY)) return each;
  return null;
}

/** Watches every card on the page; the answer ends it. */
export function steadyPress(page: Document = document): () => void {
  const places = new WeakMap<Element, Place>();
  const scrollers = new WeakMap<Element, Element | null>();
  let pushed = Number.NEGATIVE_INFINITY;
  let timer: ReturnType<typeof setInterval> | undefined;
  const cards = () => page.querySelectorAll(CARD_THAT_ASKS);

  const marked = (button: Element, place: Place, now: number): Place => {
    const rests = now - place.since < RESTS_MS;
    if (button.hasAttribute(RESTS) !== rests) button.toggleAttribute(RESTS, rests);
    return place;
  };
  const see = (button: Element, now: number): Place => {
    const { left, top } = button.getBoundingClientRect();
    const known = places.get(button);
    if (!known) scrollers.set(button, scrollerOf(button));
    const list = scrollers.get(button);
    /** Where it stands in all that the list holds: no scroll changes it. */
    const inside = top + (list ? list.scrollTop - list.getBoundingClientRect().top : 0);
    const moved = !known || Math.abs(top - known.top) > SLIP || Math.abs(left - known.left) > SLIP;
    if (known && !moved) return marked(button, known, now);
    const theirs = known && now - pushed < COASTS_MS && Math.abs(inside - known.inside) <= SLIP;
    // They have put it there themselves, whatever the chat did right before.
    const place = { left, top, inside, came: known?.came ?? now, since: theirs ? known.came : now };
    places.set(button, place);
    return marked(button, place, now);
  };
  /** `fresh` looks only at buttons it has never seen. */
  const look = (fresh = false) => {
    const now = Date.now();
    let any = false;
    for (const card of cards())
      for (const button of card.querySelectorAll("button")) {
        any = true;
        if (!fresh || !places.has(button)) see(button, now);
      }
    if (any) timer ??= setInterval(() => document.hidden || look(), LOOK_MS);
    else {
      clearInterval(timer);
      timer = undefined;
    }
  };
  const push = () => {
    pushed = Date.now();
  };
  const click = (event: MouseEvent) => {
    if (event.detail === 0 || !(event.target instanceof Element)) return;
    const button = event.target.closest("button");
    if (!button?.closest(CARD_THAT_ASKS)) return;
    const now = Date.now();
    if (now - see(button, now).since >= RESTS_MS) return;
    event.preventDefault();
    event.stopImmediatePropagation();
  };
  // A new card is seen the moment it is there, not at the next look. One that is known is not: when an answer grows above
  // it, the chat puts it back a moment later, and to the person it never moved.
  const observer = new MutationObserver(() => {
    if (timer !== undefined || page.querySelector(CARD_THAT_ASKS)) look(true);
  });
  observer.observe(page.documentElement, { childList: true, subtree: true });
  const quiet = { capture: true, passive: true } as const;
  for (const name of ["wheel", "touchmove", "keydown"] as const) page.addEventListener(name, push, quiet);
  page.addEventListener("click", click, true);
  look();
  return () => {
    clearInterval(timer);
    observer.disconnect();
    for (const name of ["wheel", "touchmove", "keydown"] as const) page.removeEventListener(name, push, quiet);
    page.removeEventListener("click", click, true);
  };
}
