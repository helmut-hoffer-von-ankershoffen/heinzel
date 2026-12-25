import { type RefObject, useEffect, useRef } from "react";

/** Keeps a strip on its page while its width changes, as when a column beside it folds: WebKit leaves it between two. */
export function useKeepsPage(strip: RefObject<HTMLElement | null>, page: number): void {
  const shown = useRef(page);
  shown.current = page;
  useEffect(() => {
    const element = strip.current;
    if (!element) return;
    let width = element.clientWidth;
    const seen = new ResizeObserver(() => {
      if (element.clientWidth === width) return;
      width = element.clientWidth;
      element.scrollTo({ left: shown.current * width, behavior: "instant" });
    });
    seen.observe(element);
    return () => seen.disconnect();
  }, [strip]);
}
