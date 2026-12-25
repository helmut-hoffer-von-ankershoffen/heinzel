/**
 * A card that waits for the person stands below the newest message: when it comes, bring it into view as far as its
 * buttons. Never while the person scrolls or types (it comes once they pause), and not at all while they read further up.
 */

/** How far below the edge the end of the messages may lie and still count as shown, as in `stayAtEnd`. */
const SLACK = 24;
/** The room left under the card. */
const ROOM = 12;
/** How long after the last scroll or letter a person counts as done with it. */
const PAUSE_MS = 2000;

export type CardInView = {
  /** A new card stands in `card`. */
  arrived: () => void;
  /** The conversation has just moved to its newest message: a card that could not be shown yet may come now. */
  offer: () => void;
  stop: () => void;
};

/** `list` scrolls, `end` marks the end of its messages, `card` holds what waits; what is typed beside it counts too. */
export function cardInView(list: HTMLElement, end: HTMLElement, card: HTMLElement): CardInView {
  let waiting = false;
  let quietAt = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  /** Where the list stood when the card was brought into view; null once the person did something themselves. */
  let placed: number | null = null;
  const place = () => {
    const below = card.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom + ROOM;
    if (below > 0) list.scrollTop += below;
    placed = list.scrollTop;
  };
  const bring = () => {
    if (!waiting || list.clientHeight === 0) return;
    const left = quietAt - Date.now();
    if (left > 0) {
      clearTimeout(timer);
      timer = setTimeout(bring, left);
      return;
    }
    if (end.getBoundingClientRect().bottom > list.getBoundingClientRect().bottom + SLACK) return;
    waiting = false;
    place();
  };
  // Its last lines load after it: as long as nobody touched anything, its buttons stay in view.
  const observer = new ResizeObserver(() => {
    if (waiting) bring();
    else if (placed !== null && Math.abs(list.scrollTop - placed) <= 1) place();
  });
  const busy = () => {
    quietAt = Date.now() + PAUSE_MS;
    placed = null;
  };
  const touched = () => {
    placed = null;
  };
  const panel = list.parentElement ?? list;
  const listeners: [HTMLElement, keyof HTMLElementEventMap, () => void][] = [
    [list, "wheel", busy],
    [list, "touchmove", busy],
    [panel, "input", busy],
    [list, "pointerdown", touched],
    [list, "keydown", touched],
  ];
  for (const [element, name, does] of listeners) element.addEventListener(name, does, { passive: true });
  observer.observe(list);
  observer.observe(card);
  return {
    arrived: () => {
      waiting = true;
      placed = null;
      bring();
    },
    offer: bring,
    stop: () => {
      clearTimeout(timer);
      observer.disconnect();
      for (const [element, name, does] of listeners) element.removeEventListener(name, does);
    },
  };
}
