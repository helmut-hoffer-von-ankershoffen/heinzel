// The heading a press on the picture or the gauge leads to: it comes into sight and takes the focus, once.
import { type RefObject, useEffect, useRef } from "react";
import { toTop } from "./holdPlace";
import { askFor, type Part, useAsked } from "./parts";

export function useLed(part: Part): RefObject<HTMLHeadingElement | null> {
  const heading = useRef<HTMLHeadingElement>(null);
  const asked = useAsked() === part;
  useEffect(() => {
    if (!asked) return;
    // After the view has come to its place, and after a sheet has taken the focus itself.
    const frame = requestAnimationFrame(() => {
      const element = heading.current;
      // Another Heinzel's view, kept for the words in it, is asked nothing.
      if (!element?.isConnected) return;
      // A person can already be typing in the reopened view by the time this frame runs.
      const active = document.activeElement;
      if (
        active?.matches("textarea, input, select, [contenteditable=true]") &&
        element.closest("[data-inside-view]")?.contains(active)
      ) {
        askFor(null);
        return;
      }
      toTop(element);
      element.focus({ preventScroll: true });
      askFor(null);
    });
    return () => cancelAnimationFrame(frame);
  }, [asked]);
  return heading;
}
