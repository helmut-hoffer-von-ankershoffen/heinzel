// A narrow field has one row. While somebody writes, the buttons between the words and Send give their room to the words
// and stand in the menu of the plus; with an empty field they are back.
import type { LucideIcon } from "lucide-react";
import { type MouseEvent, type RefObject, useLayoutEffect, useRef } from "react";

/** One of these buttons, as a line of the menu. */
export type AsideLine = { sign: LucideIcon; words: string; onPress: () => void };

/** Below this width of the field, in pixels, there is no room for both; `@max-[33rem]` in the classes says the same. */
export const NARROW = 528;
export const isNarrow = (field: HTMLElement | null) => !!field && field.offsetWidth < NARROW;

/** A button that has just moved takes no press for this long: the finger was on its way to what stood there before. */
export const JUST_MOVED_MS = 500;

/** Put on `onClickCapture` of what comes and goes with `there`: it lets no press through that comes too early. */
export function useJustMoved(field: RefObject<HTMLElement | null>, there: boolean) {
  const known = useRef(there);
  const came = useRef(Number.NEGATIVE_INFINITY);
  useLayoutEffect(() => {
    if (known.current === there) return;
    known.current = there;
    if (there) came.current = performance.now();
  }, [there]);
  return (event: MouseEvent) => {
    // A key presses what has the focus, so it can't miss; its click counts no presses.
    if (event.detail === 0 || !isNarrow(field.current) || performance.now() - came.current >= JUST_MOVED_MS) return;
    event.preventDefault();
    event.stopPropagation();
  };
}

/** The focus goes back to a button, or to the plus of its chat while the button has stepped aside. */
export function focusBack(button: HTMLElement | null) {
  button?.focus();
  if (button && document.activeElement !== button)
    button.closest("[data-chat-field]")?.querySelector<HTMLElement>("[data-chat-plus]")?.focus();
}
