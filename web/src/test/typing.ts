// A keystroke that races a render (bead p0hz, 3z3q): the browser puts the character into the field first, then an
// unrelated commit (a turn ending, a query refetch) lands, and only then does React read the input event. A controlled
// field writes its older state back during that commit and then sees no change: the character is gone.
import { fireEvent } from "@testing-library/react";

/** Type `value` into `field` the way the browser does, with `commit` (e.g. a rerender) landing before React reads it. */
export function typeDuringCommit(field: HTMLElement, value: string, commit: () => void): void {
  const prototype = field instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(prototype, "value")?.set?.call(field, value);
  commit();
  fireEvent.input(field);
}
