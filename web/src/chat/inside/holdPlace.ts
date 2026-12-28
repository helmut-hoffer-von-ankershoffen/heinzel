// The view is moved between the page and the chat as it stands: what was read stays at the same height, and what had
// the focus has it still. Both are noted while it is used, for the old place is gone by the time of the move.
const ABOVE_TOP = 16;
const ROWS = "h3, h4, p, li, dt, label, input, textarea, button, summary";

/** The box the view scrolls in: its own while it is small, the page's while it is large. */
export function scrollerOf(inside: HTMLElement): HTMLElement | null {
  for (let box: HTMLElement | null = inside; box; box = box.parentElement) {
    const { overflowY } = getComputedStyle(box);
    if (overflowY === "auto" || overflowY === "scroll") return box;
  }
  return null;
}

/** Where what can be read begins: below the head, where that stands over it. */
function topOf(host: HTMLElement, scroller: HTMLElement): number {
  const heads = [...host.querySelectorAll<HTMLElement>("[data-inside-head]")];
  return Math.max(scroller.getBoundingClientRect().top, ...heads.map((head) => head.getBoundingClientRect().bottom));
}

/** Bring a part to the top of what can be read. The box of the view alone moves, never what is around it. */
export function toTop(element: HTMLElement): void {
  const host = element.closest<HTMLElement>("[data-inside-view]");
  const scroller = scrollerOf(element);
  if (host && scroller) scroller.scrollTop += element.getBoundingClientRect().top - topOf(host, scroller) - ABOVE_TOP;
}

export type HeldPlace = {
  /** After the move: once now, and once more after the page has gone to its own top. */
  restore: () => void;
  /** It was closed: what had the focus gave it back, and does not get it when the view opens again. */
  closed: () => void;
  stop: () => void;
};

export function holdPlace(host: HTMLElement): HeldPlace {
  let read: { row: Element; below: number } | null = null;
  let focused: HTMLElement | null = null;
  let frame = 0;
  const content = () => host.querySelector<HTMLElement>("[data-inside-scroll]");
  const note = () => {
    frame = 0;
    const box = content();
    const scroller = box && scrollerOf(box);
    if (!scroller || !host.isConnected) return;
    if (scroller.scrollTop <= 0) {
      read = null;
      return;
    }
    const top = topOf(host, scroller);
    const row = [...box.querySelectorAll(ROWS)].find((one) => {
      const at = one.getBoundingClientRect();
      return at.height > 0 && at.top >= top - 1;
    });
    read = row ? { row, below: row.getBoundingClientRect().top - top } : null;
  };
  const soon = () => {
    frame ||= requestAnimationFrame(note);
  };
  const scrolled = (event: Event) => {
    if (event.target instanceof Element && (event.target.contains(host) || host.contains(event.target))) soon();
  };
  const focusIn = (event: FocusEvent) => {
    focused = event.target instanceof HTMLElement ? event.target : null;
  };
  const focusOut = () =>
    queueMicrotask(() => {
      // Moved, it went with its old place; else the person has left it.
      if (host.isConnected && !host.contains(document.activeElement)) focused = null;
    });
  const back = () => {
    const box = content();
    const scroller = box && scrollerOf(box);
    if (!scroller) return;
    if (read?.row.isConnected)
      scroller.scrollTop += read.row.getBoundingClientRect().top - topOf(host, scroller) - read.below;
    else scroller.scrollTop = 0;
  };
  document.addEventListener("scroll", scrolled, { capture: true, passive: true });
  host.addEventListener("pointerdown", soon, true);
  host.addEventListener("focusin", focusIn);
  host.addEventListener("focusout", focusOut);
  return {
    restore: () => {
      cancelAnimationFrame(frame);
      frame = 0;
      const was = read;
      if (focused?.isConnected && document.activeElement !== focused) focused.focus({ preventScroll: true });
      back();
      requestAnimationFrame(() => {
        read = was;
        back();
      });
    },
    closed: () => {
      focused = null;
    },
    stop: () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("scroll", scrolled, { capture: true });
      host.removeEventListener("pointerdown", soon, true);
      host.removeEventListener("focusin", focusIn);
      host.removeEventListener("focusout", focusOut);
    },
  };
}
