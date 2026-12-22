/**
 * Keep a scrolled list at its end when only its height changes, as a phone's on-screen keyboard does: the browser keeps
 * the top in place, so the newest message would slip behind the composer. Someone who scrolled up stays where they are.
 */

/** How far below the edge the end may lie and still count as shown. */
const SLACK = 24;

/** `shown` records the present position, for a caller that has just scrolled the list itself. */
export function stayAtEnd(list: HTMLElement, end: HTMLElement): { shown: () => void; stop: () => void } {
  let height = list.clientHeight;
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
    remember(height);
  };
  // A scroll can be reported after the list shrank and before the observer saw it: judge it by the taller list.
  const scrolled = () => remember(Math.max(height, list.clientHeight));
  const observer = new ResizeObserver(() => {
    const now = list.clientHeight;
    if (now === 0 || now === height) return;
    if (atEnd) list.scrollTop = bottom - now;
    shown();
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
