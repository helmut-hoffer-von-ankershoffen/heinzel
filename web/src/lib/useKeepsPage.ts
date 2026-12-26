import { type RefObject, useCallback, useEffect, useRef } from "react";

/**
 * Keeps a strip on its page while its width changes, as when a column beside it folds: WebKit leaves it between two.
 * Returns whether the strip still has the width it was placed for. If not, a scroll is the browser's, and no swipe.
 */
export function useKeepsPage(strip: RefObject<HTMLElement | null>, page: number): () => boolean {
  const shown = useRef(page);
  shown.current = page;
  const width = useRef(0);
  useEffect(() => {
    const element = strip.current;
    if (!element) return;
    width.current = element.clientWidth;
    const seen = new ResizeObserver(() => {
      if (element.clientWidth === width.current) return;
      width.current = element.clientWidth;
      element.scrollTo({ left: shown.current * width.current, behavior: "instant" });
    });
    seen.observe(element);
    return () => seen.disconnect();
  }, [strip]);
  // Drawn without a width, as in a pane that was closed, it has not been placed yet: nothing to compare with.
  return useCallback(() => width.current === 0 || strip.current?.clientWidth === width.current, [strip]);
}
