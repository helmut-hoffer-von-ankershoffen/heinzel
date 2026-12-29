// The one rule for a line that opens its pane when pointed at: pointing and focus show it, a press keeps it open, the
// next press closes it. Closed over a resting pointer it stays closed until that pointer has left the line.
import { type PointerEvent, type RefObject, useEffect, useRef, useState } from "react";
import { focusReturns } from "./paneFocus";

/** Closed a moment after the pointer leaves, so that it can cross the gap to the pane and its buttons. */
const CLOSE_DELAY = 200;

export function usePreviewPane({
  shown = true,
  parts,
}: {
  /** Whether the line itself is on screen; one that is put away forgets its pane. */
  shown?: boolean;
  /** What belongs to it: a press anywhere else lets go of a kept pane. */
  parts: RefObject<HTMLElement | null>[];
}) {
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [pinned, setPinned] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  /** The pointer is on the line, and the pane was closed under it: only its coming back opens the pane again. */
  const onLine = useRef(false);
  const closedUnder = useRef(false);
  const own = useRef(parts);
  own.current = parts;

  const close = () => {
    window.clearTimeout(timer.current);
    closedUnder.current = onLine.current;
    setHovered(false);
    setFocused(false);
    setPinned(false);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  useEffect(() => {
    if (shown) return;
    onLine.current = false;
    closedUnder.current = false;
    setHovered(false);
    setFocused(false);
    setPinned(false);
  }, [shown]);
  useEffect(() => {
    if (!pinned) return;
    const outside = (event: MouseEvent) => {
      if (!own.current.some((part) => part.current?.contains(event.target as Node))) setPinned(false);
    };
    window.addEventListener("mousedown", outside);
    return () => window.removeEventListener("mousedown", outside);
  }, [pinned]);

  return {
    open: shown && (hovered || focused || pinned),
    pinned,
    pin: () => setPinned(true),
    close,
    /** A press on the line: the first keeps the pane, whatever showed it before; the second closes it. */
    press: () => (pinned ? close() : setPinned(true)),
    /** For a pane that takes the focus: also one that comes back to it from a dialog. */
    focusInside: () => setFocused(true),
    /** For the line's button. */
    line: {
      onPointerMove: (event: PointerEvent) => {
        if (event.pointerType !== "touch") onLine.current = true;
      },
      onMouseLeave: () => {
        onLine.current = false;
        closedUnder.current = false;
      },
    },
    /** For the box around the button and its pane. */
    area: {
      // Only a mouse that moves here points. When something above closes, the browser reports the resting mouse as
      // entering what appears under it, and a touch never leaves: either way the pane would open, or stay.
      onPointerMove: (event: PointerEvent) => {
        if (event.pointerType === "touch" || closedUnder.current) return;
        window.clearTimeout(timer.current);
        setHovered(true);
      },
      onMouseLeave: () => {
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setHovered(false), CLOSE_DELAY);
      },
      onFocus: () => {
        if (!focusReturns()) setFocused(true);
      },
      onBlur: (event: { relatedTarget: EventTarget | null }) => {
        if (!own.current.some((part) => part.current?.contains(event.relatedTarget as Node | null))) setFocused(false);
      },
    },
  };
}
