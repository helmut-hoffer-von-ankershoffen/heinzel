/** The `ref` of an element that is drawn over everything as soon as it is there. */
export function shownOnTop(element: HTMLElement | null): void {
  if (!element?.showPopover) return;
  element.popover = "manual";
  // React's development mode hands over the same element twice.
  if (!element.matches(":popover-open")) element.showPopover();
}
