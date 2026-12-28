// What a person opens in the talk by a press: it comes into view, and from then on it stays where it is while the answer
// goes on below it (`lib/stayAtEnd.ts`).
import { type RefObject, useCallback, useEffect, useRef } from "react";
import { showInChat } from "@/chat/showInChat";
import { staysHere } from "@/lib/stayAtEnd";

export type Shown<Part extends HTMLElement> = {
  /** All of it: what was pressed, and what opened below. */
  place: RefObject<Part | null>;
  pressed: () => void;
  /** What it holds has been read, so there is more of it to see. */
  read: () => void;
};

export function useShown<Part extends HTMLElement>(open: boolean): Shown<Part> {
  const place = useRef<Part>(null);
  const press = useRef(false);
  /** It was opened by a press, and what it holds is still being read. */
  const reads = useRef(false);
  useEffect(() => {
    if (!press.current) return;
    press.current = false;
    reads.current = open;
    staysHere(place.current, open);
    if (open) showInChat(place.current);
  }, [open]);
  const pressed = useCallback(() => {
    press.current = true;
  }, []);
  const read = useCallback(() => {
    if (reads.current) showInChat(place.current);
    reads.current = false;
  }, []);
  return { place, pressed, read };
}
