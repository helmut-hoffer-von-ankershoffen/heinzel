// The one rule for a line that opens its pane when pointed at: pointing and focus show it, a press keeps it open, the
// next press closes it. Closed over a resting pointer it stays closed until that pointer has left the line.
import { type PointerEvent, type RefObject, useEffect, useRef, useState } from "react";
import { focusReturns } from "./paneFocus";
import { useMedia } from "./useMedia";

/** Closed a moment after the pointer leaves, so that it can cross the gap to the pane and its buttons. */
const CLOSE_DELAY = 200;

/** A finger on a small screen: the pane then carries its own Close, since nothing points away from it. */
export const useFingerPane = () =>
  useMedia("(pointer: coarse) and (max-width: 639px), (pointer: coarse) and (max-height: 480px)");

/** How far a finger may wander and still have tapped. */
const TAP_SLOP = 10;

/** How long the frames stay deaf after a tap closed a pane: Chromium aims the tap's click only after the release. */
const TAP_HOLD = 300;

let lift: number | undefined;
let holder: object | undefined;

function holdFrames(by: object) {
  window.clearTimeout(lift);
  holder = by;
  document.body.setAttribute("data-pane-closing", "");
  lift = window.setTimeout(freeFrames, TAP_HOLD);
}

/** `by`: only if that pane's tap is the one they are held for. */
function freeFrames(by?: object) {
  if (by && by !== holder) return;
  window.clearTimeout(lift);
  holder = undefined;
  document.body.removeAttribute("data-pane-closing");
}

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
  const shut = useRef(close);
  shut.current = close;
  const self = useRef({});
  useEffect(() => () => freeFrames(self.current), []);
  useEffect(() => {
    if (!pinned) return;
    // A kept pane guards the frames itself, and those inside it take presses.
    freeFrames();
    const beside = (target: EventTarget | null) => !own.current.some((part) => part.current?.contains(target as Node));
    const outside = (event: MouseEvent) => {
      if (beside(event.target)) setPinned(false);
    };
    // A finger's tap beside it closes it, whatever held the focus: a touch browser need not send a mouse's events, and
    // the focus that went into the pane would keep it open. A scroll is cancelled by the browser and closes nothing.
    let down: { id: number; x: number; y: number } | null = null;
    const press = (event: globalThis.PointerEvent) => {
      if (event.pointerType === "mouse" || !event.isPrimary) return;
      // A dialog over the page, one the pane itself may have opened, is not "beside" it.
      const dialog = (event.target as Element).closest?.('dialog, [role="dialog"], [role="alertdialog"]');
      const over = dialog && !own.current.some((part) => part.current && dialog.contains(part.current));
      down = beside(event.target) && !over ? { id: event.pointerId, x: event.clientX, y: event.clientY } : null;
    };
    const release = (event: globalThis.PointerEvent) => {
      if (!down || event.pointerId !== down.id) return;
      if (Math.hypot(event.clientX - down.x, event.clientY - down.y) <= TAP_SLOP) {
        holdFrames(self.current);
        shut.current();
      }
      down = null;
    };
    const cancel = () => {
      down = null;
    };
    window.addEventListener("mousedown", outside);
    window.addEventListener("pointerdown", press, true);
    window.addEventListener("pointerup", release, true);
    window.addEventListener("pointercancel", cancel, true);
    return () => {
      window.removeEventListener("mousedown", outside);
      window.removeEventListener("pointerdown", press, true);
      window.removeEventListener("pointerup", release, true);
      window.removeEventListener("pointercancel", cancel, true);
    };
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
