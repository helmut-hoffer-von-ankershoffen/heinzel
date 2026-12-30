// A dropdown that stays usable in the visible phone viewport, including inside scrolling dialogs and panels. With
// `onClose` it takes the focus, Escape closes it and the focus goes back to its anchor (lib/paneFocus.ts).
// With `outsideCloses` a press outside it closes it too.
import { type ComponentPropsWithoutRef, type RefObject, useEffect, useLayoutEffect, useRef, useState } from "react";
import { usePaneFocus } from "@/lib/paneFocus";
import { placePopover, popoverHeight } from "@/lib/placement";
import { cn } from "@/lib/utils";
import { viewportBounds, watchViewport } from "@/lib/viewport";

type Props = Omit<ComponentPropsWithoutRef<"div">, "style"> & {
  anchor: RefObject<HTMLElement | null>;
  /** `right`: beside it, as a second menu stands beside the first. */
  side?: "above" | "below" | "right";
  /** `start`: its left edge at the anchor's, for a menu above a button at the left. */
  align?: "start";
  /** Closes it. Without it the list belongs to a field, which keeps the focus and the keys. */
  onClose?: () => void;
  /**
   * A press outside it and its anchor calls `onClose`, and still does what it lands on. The anchor toggles by itself.
   * Not for a menu with a second one beside it, nor where a preview or a field decides.
   */
  outsideCloses?: boolean;
  /** Where the focus goes as it opens: the pane, its first control, or none while it is only a preview. */
  into?: "first" | "pane" | "none";
  contentRef?: RefObject<HTMLDivElement | null>;
};

export function AnchoredPopover({
  anchor,
  side = "below",
  align,
  onClose,
  outsideCloses = false,
  into,
  contentRef,
  className,
  children,
  ...props
}: Props) {
  const pane = useRef<HTMLDivElement>(null);
  const [positioned, setPositioned] = useState(false);
  useLayoutEffect(() => {
    const update = () => {
      const target = anchor.current?.getBoundingClientRect();
      const box = pane.current?.getBoundingClientRect();
      if (!target || !box) return;
      const maxHeight = side === "right" ? Math.max(1, viewportBounds().height - 16) : popoverHeight(target);
      const { left, top, bottom } = target;
      const from = align === "start" ? { left, top, bottom, right: left + box.width } : target;
      const next = {
        ...placePopover(from, { width: box.width, height: Math.min(box.height, maxHeight) }, side),
        maxHeight,
      };
      const element = pane.current;
      if (!element) return;
      // Child queries can commit before ResizeObserver. Position at that mutation checkpoint, before a press ends.
      for (const key of ["left", "top", "maxHeight"] as const) {
        const value = `${next[key]}px`;
        if (element.style[key] !== value) element.style[key] = value;
      }
      setPositioned(true);
    };
    update();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    if (pane.current) observer?.observe(pane.current);
    if (anchor.current) observer?.observe(anchor.current);
    const mutations = new MutationObserver((records) => {
      // Placement owns these styles; observing its own writes would schedule another layout measurement.
      if (records.some((record) => record.target !== pane.current || record.attributeName !== "style")) update();
    });
    if (pane.current)
      mutations.observe(pane.current, { subtree: true, childList: true, characterData: true, attributes: true });
    const unwatch = watchViewport(update);
    window.addEventListener("scroll", update, true);
    return () => {
      observer?.disconnect();
      mutations.disconnect();
      unwatch();
      window.removeEventListener("scroll", update, true);
    };
  }, [anchor, side, align]);
  usePaneFocus({
    open: Boolean(onClose),
    shown: positioned,
    pane,
    opener: anchor,
    onClose: () => onClose?.(),
    into,
  });
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    if (!outsideCloses) return;
    const press = (event: PointerEvent) => {
      const target = event.target as Node;
      if (!pane.current?.contains(target) && !anchor.current?.contains(target)) close.current?.();
    };
    // On the way down, so that nothing on the page can keep the press from here.
    window.addEventListener("pointerdown", press, true);
    return () => window.removeEventListener("pointerdown", press, true);
  }, [outsideCloses, anchor]);
  return (
    <div
      {...props}
      ref={(element) => {
        pane.current = element;
        if (contentRef) contentRef.current = element;
      }}
      style={{ visibility: positioned ? undefined : "hidden" }}
      className={cn(
        "viewport-popover fixed z-(--layer-popover) overflow-y-auto rounded-xl border border-border bg-popover p-1.5 shadow-xl",
        className,
      )}
    >
      {children}
    </div>
  );
}
