/**
 * Keep a scrolled list at its end when only its height changes, as a phone's on-screen keyboard does: the browser keeps
 * the top in place, so the newest message would slip behind the composer. Someone who scrolled up stays where they are.
 * Only a scroll says that, never an answer that grows below meanwhile: a keyboard resizes the list in several steps.
 *
 * `grown` follows such an answer while it is written, until the person scrolls up, be it by a line; at the end again,
 * they are followed again.
 *
 * Who reads further up while the list gets another width keeps the message they read at its upper edge.
 *
 * Who opens a step of that answer reads there (`staysHere`): the list no longer goes along, until they go back to the end
 * themselves, or send a message. Only a hand that moves the list does that: not a press on a button in it, not what the
 * page then brings into view (`broughtIntoView`), and not a list that got shorter by itself.
 *
 * What belongs to the newest message can load a moment after it: a button, a line under the answer. The list goes along
 * with that as well, from `shown` until the person touches it, for what grows then is what they opened themselves.
 *
 * A list that nobody sees has no height, and nothing can be scrolled in it: a phone draws the chat behind the page. The
 * end is shown once it comes to the front, for the first time or with something new in it.
 */

/** How far below the edge the end may lie and still count as shown. */
const SLACK = 24;
/** The room left under the end when the list is scrolled to it, as `revealNewest` leaves it. */
const ROOM = 12;
/** What the person does in the list; after that, what grows in it is what they opened. A screen reader only clicks. */
const TOUCHES = ["pointerdown", "keydown", "wheel", "touchmove", "click"] as const;
/** What moves a list by hand, which a click does not. */
const MOVES: ReadonlySet<string> = new Set(["pointerdown", "keydown", "wheel", "touchmove"]);
const STAYS = "hz-stays-here";
const BROUGHT = "hz-brought-into-view";

/** The person has opened this part of a list, or folded it (`open` is false). */
export function staysHere(part: HTMLElement | null, open: boolean): void {
  part?.dispatchEvent(new CustomEvent<boolean>(STAYS, { bubbles: true, detail: open }));
}

/** The page has scrolled this list itself, to show something in it: that is not the person going back to its end. */
export function broughtIntoView(list: HTMLElement): void {
  list.dispatchEvent(new Event(BROUGHT));
}

/** A press on something in the list; on the list itself, or with the wheel, it takes hold of it. */
function presses(event: Event, list: HTMLElement): boolean {
  if (event.type === "pointerdown") return event.target !== list && (event as PointerEvent).button !== 1;
  if (event.type !== "keydown" || !["Enter", " "].includes((event as KeyboardEvent).key)) return false;
  return event.target instanceof Element && event.target.closest("button, a, summary, input") !== null;
}

/** Show the end. Where it is in view with a card below it, the card stays: only an end out of sight moves the list up. */
export function showEnd(list: HTMLElement, end: HTMLElement): void {
  const { top, bottom } = list.getBoundingClientRect();
  const at = end.getBoundingClientRect().bottom;
  if (at + ROOM > bottom || at < top) list.scrollTop += at - bottom + ROOM;
}

export interface AtEnd {
  /** Records the present position, for a caller that has just scrolled the list itself. */
  shown: () => void;
  /** Says that what the list holds has grown at its end. */
  grown: () => void;
  /** Whether the person is at the end, and not reading further up. */
  follows: () => boolean;
  /** Whether they opened something to read, and have not gone back to the end since. */
  reads: () => boolean;
  /** Says that they want the end now, as who sends a message does. */
  release: () => void;
  stop: () => void;
}

/** `opens` says whether the end is what a list shows that comes to the front for the first time. */
export function stayAtEnd(list: HTMLElement, end: HTMLElement, opens: () => boolean = () => true): AtEnd {
  let height = list.clientHeight;
  let width = list.clientWidth;
  let bottom = 0;
  let edge = 0; // the lower edge before clientHeight rounds it to a whole pixel
  let judged = 0; // the height `bottom` was noted at
  let long = 0;
  let atEnd = false;
  let follows = false;
  let untouched = false;
  let reads = false;
  let hand = false; // a wheel, a finger or a key moves the list, and it has not come back to its end since
  let scrollInput = false; // a wheel, touch or key event that has not been considered with the next scroll or resize
  let moved = false; // by the person's own hand, since they opened what they read
  // When the header and footer go before the keyboard takes its room, the list can briefly grow past where they read.
  let clippedTop: number | null = null;
  const opened = new Set<Node>(); // what they opened since they last were at the end
  let hidden = list.clientHeight === 0;
  let seen = !hidden;
  const recordBottom = (visible: number, keepEdge = false) => {
    bottom = list.scrollTop + visible;
    judged = visible;
    if (!keepEdge) {
      edge = visible === list.clientHeight ? list.scrollTop + list.getBoundingClientRect().height : bottom;
    }
  };
  const remember = (visible: number) => {
    // A hidden panel has no height and no position of its own.
    if (list.clientHeight === 0) return;
    recordBottom(visible);
    long = list.scrollHeight;
    atEnd = end.getBoundingClientRect().bottom <= list.getBoundingClientRect().top + visible + SLACK;
  };
  const shown = () => {
    height = list.clientHeight;
    width = list.clientWidth;
    remember(height);
    follows = atEnd;
  };
  /** The row at the upper edge, and how far into it: its lines wrap anew once the list gets wider or narrower. */
  let place: { row: Element; into: number } | null = null;
  const note = () => {
    const { top } = list.getBoundingClientRect();
    const row = [...list.children].find((one) => one.getBoundingClientRect().bottom > top + 1);
    const box = row?.getBoundingClientRect();
    place = row && box ? { row, into: (top - box.top) / Math.max(1, box.height) } : null;
  };
  const backToRead = () => {
    if (!place || !list.contains(place.row)) return;
    const box = place.row.getBoundingClientRect();
    list.scrollTop += box.top + place.into * box.height - list.getBoundingClientRect().top;
  };
  const toEnd = () => {
    list.scrollTop += end.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom + ROOM;
  };
  const maxTop = () => Math.max(0, list.scrollHeight - list.clientHeight);
  const atTop = (top: number) => Math.abs(list.scrollTop - top) <= 1;
  const clippedByGrowth = () => {
    const limit = maxTop();
    // WebKit can cut the position in an intermediate layout with a slightly taller list.
    return (
      list.clientHeight > height &&
      list.scrollHeight === long &&
      limit < bottom - judged - 1 &&
      list.scrollTop >= limit - SLACK
    );
  };
  const atClippedPlace = (top: number) => atTop(Math.min(top, maxTop())) || atTop(bottom - judged);
  const takeScrollInput = () => {
    const byHand = scrollInput;
    scrollInput = false;
    return byHand;
  };
  const rememberClip = (byHand: boolean) => {
    const manual = byHand && !atTop(maxTop());
    clippedTop = manual ? list.scrollTop : bottom - judged;
    remember(list.clientHeight);
    if (manual) note();
    atEnd = false;
    follows = false;
  };
  // A scroll can be reported after the list shrank and before the observer saw it: judge it by the taller list.
  const scrolled = () => {
    if (list.clientWidth !== width) return; // turned: the observer is about to see it, and to scroll
    const byHand = takeScrollInput();
    if (clippedTop === null) {
      if (!atEnd && clippedByGrowth()) return rememberClip(byHand);
    } else {
      // The browser may keep the clipped position while a reply grows, or restore it before reporting the new height.
      if (atClippedPlace(clippedTop)) return;
      // WebKit can cut the list again while the keyboard goes, before the returning bars take their space.
      // Let the resize observer restore that position, unless the person moved the list meanwhile.
      if (!byHand && list.clientHeight > height && list.scrollHeight === long && list.scrollTop < clippedTop) return;
      if (byHand && !atTop(maxTop())) return rememberClip(true);
      clippedTop = null;
    }
    const visible = Math.max(height, list.clientHeight);
    // The same lines at the lower edge: this reports the scroll made below, not the person's.
    if (atEnd && Math.abs(list.scrollTop + visible - bottom) <= 1) return;
    // A list that got taller is moved up by the browser itself, and further than it grew where the browser laid the page
    // out twice for one change (WebKit does, for what stands in a CSS container, as the message field): the lines at the
    // lower edge stay the noted ones, and the observer, which is about to see the new height, puts them there.
    // Never further down: that is a scroll of the person or the page, made just as the list got taller.
    const down = list.scrollTop > bottom - judged + 1;
    if (atEnd && !hand && !down && list.clientHeight > height && list.scrollTop + visible >= bottom - SLACK) return;
    // A browser moves the list down by itself when a row above what it shows grows, often less than all that has grown;
    // so does a card that is brought into view. `long` stays as it was: `loaded` has yet to go along with the rest.
    if (untouched && follows && list.scrollHeight > long && list.scrollTop + visible >= bottom) {
      recordBottom(visible);
      return;
    }
    // What they opened was brought into view, or less in the list has moved it by itself.
    if (reads && (!moved || list.scrollHeight < long)) {
      remember(visible);
      if (!atEnd) note();
      return;
    }
    // Less in the list moves its end up by itself; then nothing lies below what is shown.
    const up = list.scrollTop + visible < bottom && list.scrollTop + visible < list.scrollHeight - 1;
    remember(visible);
    follows = atEnd && !up;
    if (!atEnd) note();
    if (follows) {
      reads = false;
      hand = false;
    }
  };
  const loaded = () => {
    if (reads) long = list.scrollHeight;
    if (!untouched || !follows || list.scrollHeight === long) return;
    // Less in the list moves it by itself, and the browser may tell of that only once the next row has made it longer
    // again: then it reads like the person's way up. So where it stands is noted at once.
    if (list.scrollHeight < long) return shown();
    scrolled();
    // Only down: a card below the end may have been brought into view.
    const below = end.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom;
    if (!follows) return;
    if (below + ROOM > 0) showEnd(list, end);
    shown();
  };
  const observer = new ResizeObserver(() => {
    const now = list.clientHeight;
    const back = hidden && now !== 0;
    hidden = now === 0;
    if (back && (seen ? follows : opens())) {
      seen = true;
      showEnd(list, end);
      return shown();
    }
    if (now === 0) return;
    if (now === height && list.clientWidth === width) return loaded();
    const byHand = takeScrollInput();
    if (!atEnd) {
      const turned = list.clientWidth !== width;
      if (!turned && clippedTop === null && clippedByGrowth()) rememberClip(byHand);
      if (!turned && clippedTop !== null && byHand && !atClippedPlace(clippedTop)) {
        if (atTop(maxTop())) clippedTop = null;
        else rememberClip(true);
      }
      if (!turned && clippedTop !== null) {
        if (maxTop() >= clippedTop) {
          list.scrollTop = clippedTop;
          // Keep the position through the shrinking steps: the bars return as the list grows again.
          if (now > height && !byHand) clippedTop = null;
        }
        shown();
        atEnd = false;
        follows = false;
        return;
      }
      // A taller list may show the end by itself, as when the bar above it goes: they still read further up. Only one
      // with less below them than there was is moved down there by the browser, as when a phone is turned upright. That
      // is read from the position: the scroll that tells of it may come first, or be passed over as `turned`. And it is
      // read before the list goes back to what they read.
      const moved = clippedTop !== null || !atTop(bottom - judged);
      clippedTop = null;
      if (turned) backToRead();
      shown();
      if (moved) return;
      atEnd = false;
      follows = false;
      return;
    }
    // Turned, the lines wrap anew and the old position means nothing: show the end itself. And where a scroll has told
    // of this height already, what moved since is the person's.
    let keepEdge = false;
    if (list.clientWidth !== width) toEnd();
    else if (judged !== now) {
      // WebKit can round the two heights in opposite directions. Round only the final scroll position,
      // carrying the same edge through all the frames of the keyboard animation unless the browser clamps it.
      const target = Math.round(edge - list.getBoundingClientRect().height);
      list.scrollTop = target;
      keepEdge = list.scrollTop === target;
    }
    // The keyboard and something that loads late can come in one frame, and the observer tells of both at once: the
    // lines noted before are then not the end any more. Only down, as in `loaded`.
    if (untouched && follows && list.scrollHeight > long) {
      if (end.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom + ROOM > 0) showEnd(list, end);
      return shown();
    }
    height = now;
    width = list.clientWidth;
    recordBottom(now, keepEdge);
  });
  const observed = new WeakSet<Element>();
  const watch = () => {
    for (const row of list.children) {
      if (row === end) return;
      if (observed.has(row)) continue;
      observed.add(row);
      observer.observe(row);
    }
  };
  const rows = new MutationObserver(watch);
  const touched = (event: Event) => {
    untouched = false;
    if (event.type === "wheel" || event.type === "touchmove" || (event.type === "keydown" && !presses(event, list))) {
      hand = true;
      scrollInput = true;
    }
    if (presses(event, list)) moved = false;
    else if (MOVES.has(event.type)) moved = true;
  };
  const brought = () => {
    moved = false;
  };
  const stays = (event: Event) => {
    if (!reads) opened.clear();
    if ((event as CustomEvent<boolean>).detail) opened.add(event.target as Node);
    else opened.delete(event.target as Node);
    reads = [...opened].some((part) => list.contains(part)); // one of two is folded: they still read the other
    moved = false;
    if (reads) follows = false;
    else shown(); // folded, the end may be in view again
  };
  shown();
  observer.observe(list);
  watch();
  rows.observe(list, { childList: true });
  list.addEventListener("scroll", scrolled, { passive: true });
  for (const what of TOUCHES) list.addEventListener(what, touched, { passive: true });
  list.addEventListener(STAYS, stays);
  list.addEventListener(BROUGHT, brought);
  return {
    shown: () => {
      clippedTop = null;
      scrollInput = false;
      shown();
      untouched = true;
      reads = false;
    },
    grown: () => {
      if (!follows || list.clientHeight === 0) return;
      // The browser tells of a scroll a moment later, and the next words can come first: look where the list stands.
      // A list that has lost words has moved by itself, so that says nothing about the person.
      if (list.scrollHeight >= long) scrolled();
      if (!follows) return;
      showEnd(list, end);
      shown();
    },
    follows: () => follows,
    reads: () => reads,
    release: () => {
      reads = false;
    },
    stop: () => {
      observer.disconnect();
      rows.disconnect();
      for (const what of TOUCHES) list.removeEventListener(what, touched);
      list.removeEventListener("scroll", scrolled);
      list.removeEventListener(STAYS, stays);
      list.removeEventListener(BROUGHT, brought);
    },
  };
}
