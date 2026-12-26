/**
 * Keep a scrolled list at its end when only its height changes, as a phone's on-screen keyboard does: the browser keeps
 * the top in place, so the newest message would slip behind the composer. Someone who scrolled up stays where they are.
 * Only a scroll says that, never an answer that grows below meanwhile: a keyboard resizes the list in several steps.
 *
 * `grown` follows such an answer while it is written, until the person scrolls up, be it by a line; at the end again,
 * they are followed again.
 */

/** How far below the edge the end may lie and still count as shown. */
const SLACK = 24;
/** The room left under the end when the list is scrolled to it, as `revealNewest` leaves it. */
const ROOM = 12;

export interface AtEnd {
  /** Records the present position, for a caller that has just scrolled the list itself. */
  shown: () => void;
  /** Says that what the list holds has grown at its end. */
  grown: () => void;
  /** Whether the person is at the end, and not reading further up. */
  follows: () => boolean;
  stop: () => void;
}

export function stayAtEnd(list: HTMLElement, end: HTMLElement): AtEnd {
  let height = list.clientHeight;
  let width = list.clientWidth;
  let bottom = 0;
  let long = 0;
  let atEnd = false;
  let follows = false;
  const remember = (visible: number) => {
    // A hidden panel has no height and no position of its own.
    if (list.clientHeight === 0) return;
    bottom = list.scrollTop + visible;
    long = list.scrollHeight;
    atEnd = end.getBoundingClientRect().bottom <= list.getBoundingClientRect().top + visible + SLACK;
  };
  const shown = () => {
    height = list.clientHeight;
    width = list.clientWidth;
    remember(height);
    follows = atEnd;
  };
  const toEnd = () => {
    list.scrollTop += end.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom + ROOM;
  };
  // A scroll can be reported after the list shrank and before the observer saw it: judge it by the taller list.
  const scrolled = () => {
    if (list.clientWidth !== width) return; // turned: the observer is about to see it, and to scroll
    const visible = Math.max(height, list.clientHeight);
    // The same lines at the lower edge: this reports the scroll made below, not the person's.
    if (atEnd && Math.abs(list.scrollTop + visible - bottom) <= 1) return;
    // Less in the list moves its end up by itself; then nothing lies below what is shown.
    const up = list.scrollTop + visible < bottom && list.scrollTop + visible < list.scrollHeight - 1;
    remember(visible);
    follows = atEnd && !up;
  };
  const observer = new ResizeObserver(() => {
    const now = list.clientHeight;
    if (now === 0 || (now === height && list.clientWidth === width)) return;
    if (!atEnd) return shown();
    // Turned, the lines wrap anew and the old position means nothing: show the end itself.
    if (list.clientWidth === width) list.scrollTop = bottom - now;
    else toEnd();
    height = now;
    width = list.clientWidth;
    bottom = list.scrollTop + now;
  });
  shown();
  observer.observe(list);
  list.addEventListener("scroll", scrolled, { passive: true });
  return {
    shown,
    grown: () => {
      if (!follows || list.clientHeight === 0) return;
      // The browser tells of a scroll a moment later, and the next words can come first: look where the list stands.
      // A list that has lost words has moved by itself, so that says nothing about the person.
      if (list.scrollHeight >= long) scrolled();
      if (!follows) return;
      toEnd();
      shown();
    },
    follows: () => follows,
    stop: () => {
      observer.disconnect();
      list.removeEventListener("scroll", scrolled);
    },
  };
}
