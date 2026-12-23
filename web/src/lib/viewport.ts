// Fixed overlays follow the visible browser area, including keyboard and pinch-zoom changes on phones.
import { useLayoutEffect, useSyncExternalStore } from "react";

function visibleBounds() {
  const viewport = window.visualViewport;
  return {
    left: viewport?.offsetLeft ?? 0,
    top: viewport?.offsetTop ?? 0,
    width: viewport?.width ?? window.innerWidth,
    height: viewport?.height ?? window.innerHeight,
  };
}

/** The visible viewport before safe insets, for native geometry that validates insets separately. */
export function viewportFrame() {
  return visibleBounds();
}

/** The visible area inside device safe insets, for floating controls. */
export function viewportBounds() {
  const bounds = visibleBounds();
  const style = getComputedStyle(document.documentElement);
  const inset = (edge: string) => Number.parseFloat(style.getPropertyValue(`--hz-viewport-safe-${edge}`)) || 0;
  const left = inset("left"),
    right = inset("right"),
    top = inset("top"),
    bottom = inset("bottom");
  return {
    left: bounds.left + left,
    top: bounds.top + top,
    width: Math.max(0, bounds.width - left - right),
    height: Math.max(0, bounds.height - top - bottom),
  };
}

export function watchViewport(update: () => void): () => void {
  window.addEventListener("resize", update);
  window.visualViewport?.addEventListener("resize", update);
  window.visualViewport?.addEventListener("scroll", update);
  return () => {
    window.removeEventListener("resize", update);
    window.visualViewport?.removeEventListener("resize", update);
    window.visualViewport?.removeEventListener("scroll", update);
  };
}

/** The field being written in, moved into view: the keyboard took the room below it after it got the focus. */
function showField() {
  const field = document.activeElement;
  if (!(field instanceof HTMLElement && (field.matches("input, textarea, select") || field.isContentEditable))) return;
  // With hardly any height left its panel fills the room; whole, the last lines above the field are there too.
  if (document.documentElement.dataset.lowWriting) {
    const panel = field.closest<HTMLElement>(".workspace-panel");
    if (panel && panel.offsetHeight <= visibleBounds().height) panel.scrollIntoView({ block: "nearest" });
  }
  field.scrollIntoView({ block: "nearest" });
}

/** Under this visible height the bars leave no line for what is written: a phone in landscape with its keyboard. */
export const LOW_HEIGHT = 300;
/** A press on Send may take the focus from the field: the bars stay away until it has arrived. */
export const LOW_LINGER_MS = 500;
const TEXT_FIELD =
  "textarea, input:not([type=checkbox], [type=radio], [type=range], [type=button], [type=submit], [type=file], [type=color])";

/** The text field somebody writes in: the one a keyboard on the screen is there for. */
export function writtenField(): HTMLElement | null {
  const field = document.activeElement;
  return field instanceof HTMLElement && (field.matches(TEXT_FIELD) || field.isContentEditable) ? field : null;
}

/** Whether somebody writes in the workspace itself. A dialog or a menu over it has its own room. */
function writes(): boolean {
  return writtenField()?.closest(".workspace-area") != null;
}

/**
 * Marks the page while somebody writes where hardly any height is left (`data-low-writing`): index.css then lets the
 * bars go, so the field and the last lines above it stay. It ends with the keyboard, not with the focus.
 */
function markLowWriting(height: number): void {
  const root = document.documentElement;
  if (height >= LOW_HEIGHT) delete root.dataset.lowWriting;
  else if (writes()) root.dataset.lowWriting = "true";
}

/** Share the visible bounds with CSS-sized dialogs and popovers. */
export function useVisualViewport(): void {
  useLayoutEffect(() => {
    const root = document.documentElement;
    let height = Number.POSITIVE_INFINITY;
    let frame = 0;
    const update = () => {
      for (const [key, value] of Object.entries(visibleBounds()))
        root.style.setProperty(`--hz-viewport-${key}`, `${value}px`);
      root.dataset.keyboardOpen = String(
        visibleBounds().height * (window.visualViewport?.scale ?? 1) < window.innerHeight - 100,
      );
      // Keyboard changes reduce available layout height; pinch zoom alone must not reflow the workspace.
      const before = height;
      height = visibleBounds().height * (window.visualViewport?.scale ?? 1);
      root.style.setProperty("--hz-layout-height", `${height}px`);
      markLowWriting(height);
      // Only a keyboard takes this much at once; the new height has to be laid out first.
      if (Number.isFinite(before) && height < before - 100) {
        cancelAnimationFrame(frame);
        frame = requestAnimationFrame(showField);
      }
    };
    // Without a keyboard to come, as in a low window, the focus alone says it; and there it alone says the end.
    let linger: ReturnType<typeof setTimeout> | undefined;
    const focused = () => {
      clearTimeout(linger);
      markLowWriting(height);
    };
    const blurred = () => {
      clearTimeout(linger);
      linger = setTimeout(() => {
        if (!writes()) delete root.dataset.lowWriting;
      }, LOW_LINGER_MS);
    };
    update();
    const unwatch = watchViewport(update);
    document.addEventListener("focusin", focused);
    document.addEventListener("focusout", blurred);
    return () => {
      unwatch();
      document.removeEventListener("focusin", focused);
      document.removeEventListener("focusout", blurred);
      clearTimeout(linger);
      cancelAnimationFrame(frame);
      for (const key of ["left", "top", "width", "height"]) root.style.removeProperty(`--hz-viewport-${key}`);
      root.style.removeProperty("--hz-layout-height");
      delete root.dataset.keyboardOpen;
      delete root.dataset.lowWriting;
    };
  }, []);
}

const watchKeyboard = (listener: () => void) => {
  const observer = new MutationObserver(listener);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-keyboard-open"] });
  return () => observer.disconnect();
};

/** Whether the on-screen keyboard covers the page (`useVisualViewport` sets it): the visible height is then short. */
export function useKeyboardOpen(): boolean {
  return useSyncExternalStore(watchKeyboard, () => document.documentElement.dataset.keyboardOpen === "true");
}
