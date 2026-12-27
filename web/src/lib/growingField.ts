// A text box as high as its text, from its `rows` up to a third of the window; what is longer scrolls in it. By script
// and not by `field-sizing`, which the older Safari of the Mac app doesn't know.
import { type RefObject, useLayoutEffect } from "react";

/** Its classes; the rule for hardly any height at all (`data-low-writing`) still wins over them. */
export const GROWING = "h-(--text-height) max-h-[calc(var(--hz-viewport-height,100dvh)/3)]";

function measure(field: HTMLTextAreaElement) {
  const row = field.parentElement;
  if (!row || field.offsetWidth === 0) return; // hidden: it has no height of its own now
  // The row keeps its height meanwhile, so that the conversation above it never moves for a measurement.
  const { height } = row.style;
  row.style.height = `${row.offsetHeight}px`;
  field.style.height = "auto";
  const wanted = field.scrollHeight + field.offsetHeight - field.clientHeight;
  field.style.removeProperty("height");
  row.style.height = height;
  field.style.setProperty("--text-height", `${wanted}px`);
}

/** Fit `field` to `text` now, and again when its width changes; not at all while it is not `on`. */
export function useGrowingField(field: RefObject<HTMLTextAreaElement | null>, text: string, on: boolean) {
  // biome-ignore lint/correctness/useExhaustiveDependencies: the text is in the field already; its change is the occasion
  useLayoutEffect(() => {
    if (on && field.current) measure(field.current);
  }, [field, text, on]);
  useLayoutEffect(() => {
    const element = field.current;
    if (!on || !element) return;
    let width = element.offsetWidth;
    let frame = 0;
    const observer = new ResizeObserver(() => {
      if (element.offsetWidth === width) return;
      width = element.offsetWidth;
      // In the next frame: a new height within this notice is a loop to the browser, and WebKit reports it as an error.
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => measure(element));
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [field, on]);
}

/** The cursor stands after the text, and its line is in view. */
export function cursorToEnd(field: HTMLInputElement | HTMLTextAreaElement) {
  field.setSelectionRange(field.value.length, field.value.length);
  field.scrollTop = field.scrollHeight;
}
