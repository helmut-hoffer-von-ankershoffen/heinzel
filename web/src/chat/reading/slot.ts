// The place in a window or panel that a text takes while it is read. What lies under it stays as it was, so the way back
// leads to the same place, and nobody reaches it meanwhile.
import { createContext, type RefObject } from "react";

export type Slot = { place: HTMLElement | null; under: RefObject<HTMLElement | null> };
/** Null on a page: there the text stands beside its list, or in the list's place where that is too narrow. */
export const ReadingSlot = createContext<Slot | null>(null);
