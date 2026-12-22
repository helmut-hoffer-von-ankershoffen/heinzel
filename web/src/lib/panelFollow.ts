/**
 * After a tab or header action scrolls the phone workspace to a panel, keep that panel's top in view while the page
 * above it is still loading (the Doctor page's process activity can arrive during the scroll and push the panel down).
 * Bringing the composer into view (Shell does it when the keyboard opens) cuts the smooth scroll short as well, with the
 * panel's end still under the footer. The scroll is then finished, if the panel fits. The person's own wheel, touch,
 * press or key ends it, but not the text they type into the panel; so does the returned stop.
 */

/** A scroll without an event for this long has come to rest, in milliseconds. */
const REST = 150;
/** How often a scroll that was cut short is finished. */
const TRIES = 3;

/** Whether an element is a text field of the panel. */
function isField(element: EventTarget | null, panel: HTMLElement): boolean {
  return (
    element instanceof HTMLElement &&
    panel.contains(element) &&
    element.matches('input, textarea, [contenteditable="true"]')
  );
}

/** Whether a key enters or deletes text in a field of the panel, so it moves neither the scroll nor the focus. */
function typing(event: Event, panel: HTMLElement): boolean {
  return (
    event instanceof KeyboardEvent &&
    !event.ctrlKey &&
    !event.metaKey &&
    (event.key.length === 1 || ["Backspace", "Delete", "Shift"].includes(event.key)) &&
    isField(event.target, panel)
  );
}

export function followPanel(
  scroller: HTMLElement,
  page: HTMLElement,
  panel: HTMLElement,
  behavior: ScrollBehavior,
): () => void {
  let height = page.offsetHeight;
  let active = true;
  const ends = ["wheel", "touchstart", "pointerdown", "keydown"];
  // The panel's own height is capped at the room, also when its content runs over (a phone's keyboard in landscape).
  const fits = () => scroller.scrollHeight - panel.offsetTop <= scroller.clientHeight + 1;
  const align = () => {
    if (!active || page.offsetHeight === height || !scroller.contains(panel)) return;
    height = page.offsetHeight;
    // Its top would push the field in use under the footer; the workspace anchor keeps that field in place instead.
    if (!fits() && isField(document.activeElement, panel)) return;
    scroller.scrollTo?.({ top: panel.offsetTop, behavior });
  };
  let timer: number | undefined;
  let tries = 0;
  const settle = () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(finish, REST);
  };
  const finish = () => {
    const top = Math.min(panel.offsetTop, scroller.scrollHeight - scroller.clientHeight);
    const short = Math.abs(scroller.scrollTop - top) > 1;
    // A panel taller than the room keeps what the browser chose to show, such as the focused field.
    if (short && tries < TRIES && scroller.contains(panel) && fits()) {
      tries += 1;
      scroller.scrollTo?.({ top: panel.offsetTop, behavior });
      settle();
    } else scroller.removeEventListener("scroll", settle);
  };
  const observer = new ResizeObserver(align);
  const stop = (event?: Event) => {
    if (event?.type === "keydown" && typing(event, panel)) return;
    active = false;
    observer.disconnect();
    window.clearTimeout(timer);
    scroller.removeEventListener("scroll", settle);
    for (const name of ends) document.removeEventListener(name, stop, true);
    // Cancel the native scroll on a press inside the workspace so the target cannot move before pointerup.
    if (
      behavior === "smooth" &&
      event instanceof PointerEvent &&
      event.button === 0 &&
      event.isPrimary &&
      event.target instanceof Node &&
      scroller.contains(event.target)
    ) {
      scroller.scrollTo?.({ top: scroller.scrollTop, left: scroller.scrollLeft, behavior: "instant" });
    }
  };
  observer.observe(page);
  scroller.addEventListener("scroll", settle, { passive: true });
  settle();
  for (const name of ends) document.addEventListener(name, stop, { capture: true, passive: true });
  return stop;
}
