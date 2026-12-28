// The two places the one view can stand in: the page of a Heinzel, and the column or sheet of its chat. Each says when
// it is there; the host moves the view into the one that is on the screen.
import { useCallback, useSyncExternalStore } from "react";

export type Slot = { sessionId: string; at: HTMLElement };
type Which = "page" | "small";
const slots: Record<Which, Slot | null> = { page: null, small: null };
const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
const put = (which: Which, slot: Slot | null) => {
  slots[which] = slot;
  for (const listener of listeners) listener();
};

/** For the element that holds the view: `<div ref={useSlotRef("page", id)} />`. */
export function useSlotRef(which: Which, sessionId: string) {
  return useCallback(
    (at: HTMLElement | null) => {
      if (!at) return;
      const slot = { sessionId, at };
      put(which, slot);
      return () => {
        if (slots[which] === slot) put(which, null);
      };
    },
    [which, sessionId],
  );
}
export const useSlot = (which: Which): Slot | null => useSyncExternalStore(subscribe, () => slots[which]);
