// Over whatever is open. While a modal dialog is open everything outside it is dead, so the picker and the notice live
// in that dialog; as a popover they are still drawn against the window, whatever the dialog moves or cuts off.
import { useSyncExternalStore } from "react";
import { OWN } from "./names";

/** The modal dialog on top, or the page. */
export function topLayer(): HTMLElement {
  const open = [...document.querySelectorAll<HTMLElement>("dialog:modal")].filter((dialog) => !dialog.matches(OWN));
  if (open.length < 2) return open[0] ?? document.body;
  // The order in the page says nothing about which was opened last; the place in the middle belongs to that one.
  const middle = document.elementFromPoint(window.innerWidth / 2, window.innerHeight / 2)?.closest("dialog:modal");
  return open.find((dialog) => dialog === middle) ?? (open.at(-1) as HTMLElement);
}

function watch(changed: () => void): () => void {
  const observer = new MutationObserver(changed);
  observer.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["open"] });
  return () => observer.disconnect();
}
/** The same, also when that dialog closes or another one opens. */
export const useTopLayer = (): HTMLElement => useSyncExternalStore(watch, topLayer);

/** The `ref` of an element that is drawn over everything as soon as it is there. */
export function shownOnTop(element: HTMLElement | null): void {
  if (!element?.showPopover) return;
  element.popover = "manual";
  // React's development mode hands over the same element twice.
  if (!element.matches(":popover-open")) element.showPopover();
}
