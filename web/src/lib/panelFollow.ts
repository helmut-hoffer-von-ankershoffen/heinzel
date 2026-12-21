/**
 * After a tab or header action scrolls the phone workspace to a panel, keep that panel's top in view while the page
 * above it is still loading (the Doctor page's process activity can arrive during the scroll and push the panel down).
 * The person's own wheel, touch, press or key ends it; so does the returned stop.
 */
export function followPanel(
  scroller: HTMLElement,
  page: HTMLElement,
  panel: HTMLElement,
  behavior: ScrollBehavior,
): () => void {
  let height = page.offsetHeight;
  let active = true;
  const ends = ["wheel", "touchstart", "pointerdown", "keydown"];
  const align = () => {
    if (!active || page.offsetHeight === height || !scroller.contains(panel)) return;
    height = page.offsetHeight;
    scroller.scrollTo?.({ top: panel.offsetTop, behavior });
  };
  const observer = new ResizeObserver(align);
  const stop = (event?: Event) => {
    active = false;
    observer.disconnect();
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
  for (const name of ends) document.addEventListener(name, stop, { capture: true, passive: true });
  return stop;
}
