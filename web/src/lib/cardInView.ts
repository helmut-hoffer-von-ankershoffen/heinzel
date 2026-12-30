/**
 * A card that waits for the person stands below the newest message: when it comes, bring it into view as far as its
 * buttons, or its beginning where it is taller than the list. Where only a little is missing, that little goes at its
 * top: its buttons are what the person needs. Never while the person scrolls or types (it comes once
 * they pause), and not at all while they read further up, or a step of an answer that they opened: that one stays where
 * it is, and the card is counted.
 *
 * One card at a time: while one is before the person, nothing that comes or grows around it moves it. What waits out of
 * sight is only counted (`told`), and comes into view once the one before it is answered.
 */
import { ASKS, CARD_THAT_ASKS } from "@/lib/steadyPress";

/** How far below the edge the end of the messages may lie and still count as shown, as in `stayAtEnd`. */
const SLACK = 24;
/** The room left under the card. */
const ROOM = 12;
/** How much may be missing for its buttons to come before its top: the room above it, and 36 px of the card itself. */
const TOP = 48;
/** How long after the last scroll or letter a person counts as done with it. */
const PAUSE_MS = 2000;
/** What grows so soon after a press or a key was opened with it. */
const OPENS_MS = 1000;

const isEmpty = (field: EventTarget | null) => field instanceof HTMLTextAreaElement && field.value === "";

/** How many cards lie below what is shown, and whether another one is in view. */
export type Below = { count: number; more: boolean };

export type CardInView = {
  /** A new card stands in `card`. */
  arrived: () => void;
  /** The conversation has just moved to its newest message: a card that could not be shown yet may come now. */
  offer: () => void;
  stop: () => void;
};

/**
 * `list` scrolls, `end` marks the end of its messages, `card` holds what waits; what is typed beside it counts too.
 * `follows` says that the person has not left the end: an answer's last lines may come after the list was moved there.
 * `reads` says that they opened something to read, and have not gone back to the end since.
 */
export function cardInView(
  list: HTMLElement,
  end: HTMLElement,
  card: HTMLElement,
  follows: () => boolean = () => false,
  told: (below: Below) => void = () => {},
  reads: () => boolean = () => false,
): CardInView {
  let waiting = false;
  let quietAt = 0;
  /** The field that was typed in last; once it is empty the message is sent, and nobody types any more. */
  let field: EventTarget | null = null;
  let touchedAt = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  /** Where the list stood when the card was brought into view; null once the person touched the list. */
  let placed: number | null = null;
  /** The card before the person, and where its beginning stands in the list's view. */
  let front: Element | null = null;
  let stands = 0;
  /** The card whose top went for its buttons; null once the person touched the list. */
  let cut: Element | null = null;
  /** Whether its buttons were in view. */
  let could = false;
  let height = list.clientHeight;
  let width = list.clientWidth;
  let below: Below = { count: 0, more: false };

  const cards = (): Element[] => [...card.querySelectorAll(CARD_THAT_ASKS)].filter((one) => one.clientHeight > 0);
  const within = (one: Element) => {
    const [mine, all] = [one.getBoundingClientRect(), list.getBoundingClientRect()];
    return { top: mine.top - all.top, bottom: mine.bottom - all.top, view: all.height };
  };
  /** How far down its buttons go, with the room under them. The folded details may stand below that. */
  const foot = (one: Element) => {
    const { bottom } = within(one);
    const last = [...one.querySelectorAll("button")].filter((each) => !each.closest("details")).at(-1);
    if (!last) return bottom;
    return Math.min(bottom, last.getBoundingClientRect().bottom - list.getBoundingClientRect().top + ROOM);
  };
  const inView = (one: Element) => {
    const { top, bottom, view } = within(one);
    return bottom > SLACK && top < view - SLACK;
  };
  const canPress = (one: Element) => foot(one) > SLACK && foot(one) <= within(one).view;
  const count = () => {
    const all = cards();
    const now = {
      // A letter that is being written anew is a card, but asks nothing.
      count: all.filter((one) => one.matches(ASKS) && within(one).top >= within(one).view - SLACK).length,
      more: all.some(inView),
    };
    if (now.count !== below.count || now.more !== below.more) told(now);
    below = now;
  };
  /** Where everything stands now is where it belongs. */
  const note = () => {
    if (list.clientHeight === 0) return;
    const before = front;
    if (!front?.isConnected || !inView(front)) front = cards().find(canPress) ?? null;
    // WebKit scrolls by whole pixels: what is left over is not a new place, or the card would drift with every line.
    if (front && (front !== before || Math.abs(within(front).top - stands) >= 2)) stands = within(front).top;
    could = front !== null && canPress(front);
    count();
  };
  const place = (one: Element) => {
    const { top, bottom, view } = within(one);
    const buttons = foot(one);
    /** What its buttons lack when its beginning is shown. */
    const over = buttons - top + ROOM - view;
    const slightly = over > 0 && over <= TOP;
    // Whole pixels, for WebKit drops the rest, and the buttons' edge with it.
    const down = slightly ? Math.ceil(buttons - view) : Math.min(bottom - view + ROOM, top - ROOM);
    // One that has become too tall for that shows its beginning again.
    if (down > 0 || (cut === one && !slightly)) list.scrollTop += down;
    cut = slightly ? one : null;
    placed = list.scrollTop;
    front = one;
    note();
  };
  const bring = () => {
    if (!waiting || list.clientHeight === 0 || reads()) return;
    const left = quietAt - Date.now();
    if (left > 0 && !isEmpty(field)) {
      clearTimeout(timer);
      timer = setTimeout(bring, left);
      return;
    }
    if (!follows() && end.getBoundingClientRect().bottom > list.getBoundingClientRect().bottom + SLACK) return;
    const first = front?.isConnected ? front : cards()[0];
    if (!first) return; // it is about to be drawn, and the observer tells of it
    waiting = false;
    place(first);
  };
  /** What came above the card before the person moves everything but that card. */
  const hold = () => {
    if (!front?.isConnected || list.clientHeight === 0 || reads()) return;
    const by = within(front).top - stands;
    if (Math.abs(by) >= 1) list.scrollTop += by;
  };
  const moved = () => {
    const now = list.clientHeight;
    const grew = now > height;
    const [back, turned] = [height === 0 && now > 0, height !== now];
    height = now;
    if (now === 0) return;
    const wrapped = width !== list.clientWidth;
    width = list.clientWidth;
    if (front && !front.isConnected) {
      // Answered: the next one may come.
      front = null;
      waiting ||= cards().length > 0;
    }
    if (reads()) return note();
    if (waiting) bring();
    // A long draft can leave room only for the card's beginning. As it shrinks, the chat may also have
    // moved to keep the newest line in view. Bring the buttons back unless the person moved the list.
    else if (front && grew && placed !== null && !canPress(front)) place(front);
    else if (front && (wrapped || (turned && could && !canPress(front))))
      place(front); // turned, the lines wrap anew and the chat goes to its end: the card goes along
    else if (front && back && follows())
      place(front); // the list went to the end of its messages, and that may hide a tall one
    else if (front && placed !== null && Math.abs(list.scrollTop - placed) <= 1 && cards().length === 1)
      place(front); // its last lines load after it: as long as nobody touched anything, its buttons stay in view
    else if (!turned) {
      hold();
      // A line more in the card, such as that its question has changed: its buttons stay in view. Not when the person has
      // just opened something in it.
      const alone = Math.max(quietAt, touchedAt + OPENS_MS) < Date.now();
      if (front && could && alone && !canPress(front)) place(front);
    }
    note();
  };
  const observer = new ResizeObserver(moved);
  // A question can take the place of another of the same height, and an answer that grows above moves them all.
  const drawn = new MutationObserver(() => {
    watch();
    moved();
  });
  // A picture or a late line makes a row taller without a change of its own. `stayAtEnd` hears of it first and may go to
  // the end of the messages; while a card is before the person, the card has the last word.
  const watched = new WeakSet<Element>();
  const watch = () => {
    for (const row of list.children) {
      if (watched.has(row)) continue;
      watched.add(row);
      observer.observe(row);
    }
  };
  const busy = () => {
    quietAt = Date.now() + PAUSE_MS;
    field = null;
    placed = null;
    cut = null;
  };
  const typed = (event: Event) => {
    quietAt = Date.now() + PAUSE_MS;
    field = event.target;
    if (field instanceof Node && list.contains(field)) {
      placed = null;
      cut = null;
    }
  };
  const touched = () => {
    touchedAt = Date.now();
    placed = null;
    cut = null;
  };
  const scrolled = () => {
    // Turned: the lines have wrapped anew, and the observer is about to see it and to put the card where it belongs.
    if (list.clientWidth === width) note();
  };
  const panel = list.parentElement ?? list;
  const listeners: [HTMLElement, keyof HTMLElementEventMap, (event: Event) => void][] = [
    [list, "wheel", busy],
    [list, "touchmove", busy],
    [panel, "input", typed],
    [list, "pointerdown", touched],
    [list, "keydown", touched],
    [list, "scroll", scrolled],
  ];
  for (const [element, name, does] of listeners) element.addEventListener(name, does, { passive: true });
  observer.observe(list);
  observer.observe(card);
  watch();
  drawn.observe(list, { childList: true, characterData: true, subtree: true });
  return {
    arrived: () => {
      hold();
      if (front?.isConnected && list.clientHeight > 0) return note();
      waiting = true;
      placed = null;
      bring();
      note();
    },
    offer: () => {
      // A chat that opens can have its card before its messages, and going to the newest one leaves the card below.
      if (!front?.isConnected || !canPress(front)) waiting ||= cards().length > 0;
      bring();
      note();
    },
    stop: () => {
      clearTimeout(timer);
      observer.disconnect();
      drawn.disconnect();
      for (const [element, name, does] of listeners) element.removeEventListener(name, does);
    },
  };
}
