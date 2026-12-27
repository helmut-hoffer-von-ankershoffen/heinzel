// An answer on a card is one click. Its card goes with it, and the next one moves up under the pointer: the second click
// of a double-click lands there, or one that was meant for the card before it, on a text nobody has read. Both mean
// nothing.
import { type MouseEvent, useLayoutEffect, useRef } from "react";
import type { SchemaChatAction } from "@/api/client";

/** How long a card that moved up takes no press: long enough to see that it is another one. */
const SETTLES_MS = 600;

/** Do it on the first click only; a key counts as one. */
export const onFirstClick = (act: () => void) => (event: MouseEvent) => {
  if (event.detail < 2) act();
};

/** What makes a card the one that was read. Every chat counts its own from a1, and one that turns in place, such as a
 * letter that becomes "Was this sent?", is another card under the same number. */
export const cardKey = (chat: string, { id, status, shown }: Pick<SchemaChatAction, "id" | "status" | "shown">) =>
  [chat, id, status, shown].join(" ");

/** For what holds a list of `cards`, by what `cardKey` or their question calls them: no button in it takes the second click of a double-click, nor any
 * click right after one of the cards went away. What came of a press is no card: it stands where that was, and its
 * Undo works at once. */
export function useSteadyCards(cards: readonly string[]) {
  const shown = useRef(cards);
  const moved = useRef(Number.NEGATIVE_INFINITY);
  useLayoutEffect(() => {
    if (shown.current.some((card) => !cards.includes(card))) moved.current = performance.now();
    shown.current = cards;
  });
  return {
    onClickCapture: (event: MouseEvent) => {
      if (!(event.target instanceof Element && event.target.closest("button"))) return;
      const isNew = performance.now() - moved.current < SETTLES_MS && !event.target.closest("[data-outcome]");
      if (event.detail < 2 && !isNew) return;
      event.preventDefault();
      event.stopPropagation();
    },
  };
}
