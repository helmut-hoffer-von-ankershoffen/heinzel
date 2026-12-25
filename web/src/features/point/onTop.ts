/**
 * The `ref` of an element that is drawn over everything as soon as it is there.
 *
 * React may draw it into a dialog that goes in the same moment (`useTopLayer` moves it to the page right after). It is
 * then in no page, where `showPopover` throws, and the error would take the picker with it.
 */
export function shownOnTop(element: HTMLElement | null): void {
  if (!element?.isConnected || !element.showPopover) return;
  element.popover = "manual";
  // React's development mode hands over the same element twice.
  if (!element.matches(":popover-open")) element.showPopover();
}
