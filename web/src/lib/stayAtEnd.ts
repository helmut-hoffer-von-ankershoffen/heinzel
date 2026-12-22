/**
 * Keep a scrolled list at its end when only its height changes, as a phone's on-screen keyboard does: the browser keeps
 * the top in place, so the newest message would slip behind the composer. Someone who scrolled up stays where they are.
 * Only a scroll says that, never an answer that grows below meanwhile: a keyboard resizes the list in several steps.
 */

/** How far below the edge the end may lie and still count as shown. */
const SLACK = 24;
/** The room left under the end when the list is scrolled to it, as `revealNewest` leaves it. */
const ROOM = 12;

/** `shown` records the present position, for a caller that has just scrolled the list itself. */
export function stayAtEnd(list: HTMLElement, end: HTMLElement): { shown: () => void; stop: () => void } {
  let height = list.clientHeight;
  let width = list.clientWidth;
  let bottom = 0;
  let atEnd = false;
  const remember = (visible: number) => {
    // A hidden panel has no height and no position of its own.
    if (list.clientHeight === 0) return;
    bottom = list.scrollTop + visible;
    atEnd = end.getBoundingClientRect().bottom <= list.getBoundingClientRect().top + visible + SLACK;
  };
  const shown = () => {
    height = list.clientHeight;
    width = list.clientWidth;
    remember(height);
  };
  // A scroll can be reported after the list shrank and before the observer saw it: judge it by the taller list.
  const scrolled = () => {
    if (list.clientWidth !== width) return; // turned: the observer is about to see it, and to scroll
    const visible = Math.max(height, list.clientHeight);
    // The same lines at the lower edge: this reports the scroll made below, not the person's.
    if (atEnd && Math.abs(list.scrollTop + visible - bottom) <= 1) return;
    remember(visible);
  };
  const observer = new ResizeObserver(() => {
    const now = list.clientHeight;
    if (now === 0 || (now === height && list.clientWidth === width)) return;
    if (!atEnd) return shown();
    // Turned, the lines wrap anew and the old position means nothing: show the end itself.
    if (list.clientWidth === width) list.scrollTop = bottom - now;
    else list.scrollTop += end.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom + ROOM;
    height = now;
    width = list.clientWidth;
    bottom = list.scrollTop + now;
  });
  shown();
  observer.observe(list);
  list.addEventListener("scroll", scrolled, { passive: true });
  return {
    shown,
    stop: () => {
      observer.disconnect();
      list.removeEventListener("scroll", scrolled);
    },
  };
}
