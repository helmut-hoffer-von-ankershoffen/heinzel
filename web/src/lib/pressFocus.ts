// A button someone presses has the focus, in every browser. WebKit (Safari and the Mac app) and Firefox on a Mac leave
// it where it was or on the page: then Escape, the arrow keys and "back to the button that opened it" have no button to
// go by. This gives it to the button when the press counts, before any handler of the app runs, as Chromium does.

/** What a press focuses in Chromium and leaves alone in WebKit; a text field takes the focus in both. */
const PRESSABLE = "button, a[href], summary, input";

/** Start it once per window; returns what stops it. */
export function focusPressedButtons(): () => void {
  let refused = false;
  // A list that keeps the typing in its field refuses the focus on the way down: so it stays refused.
  const down = (event: MouseEvent) => {
    refused = event.defaultPrevented;
  };
  const press = (event: MouseEvent) => {
    const button = event.target instanceof Element ? event.target.closest<HTMLElement>(PRESSABLE) : null;
    const holder = document.activeElement;
    // The page, or a pane around the button, has it when nothing does. Anything else took it on purpose and keeps it:
    // a field on an iPhone, whose keyboard would close.
    if (button && !refused && (!holder || (holder !== button && holder.contains(button))))
      button.focus({ preventScroll: true });
    refused = false;
  };
  window.addEventListener("mousedown", down);
  window.addEventListener("click", press, true);
  return () => {
    window.removeEventListener("mousedown", down);
    window.removeEventListener("click", press, true);
  };
}
