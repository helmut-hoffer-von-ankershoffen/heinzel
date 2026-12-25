// A name that uses all the room its row gives it, and is shortened only when it really does not fit: a dotted name
// (`hz modules.system.daemon`) loses its middle first (`hz …system.daemon`, then `hz …daemon`), keeping the part that
// tells names apart; anything else ends in an ellipsis. The whole name stays in the tooltip and for screen readers.
// With `wrap`, the name is never shortened: it wraps onto a second line and only a name past two lines ends in an
// ellipsis (a share bar's legend, where a cut name was the bug).
import { useLayoutEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";

/** Shorter forms of a dotted name, longest first, each keeping the last segment; none for a name without dots. */
export function shorterForms(name: string): string[] {
  const start = name.lastIndexOf(" ") + 1;
  const prefix = name.slice(0, start);
  const segments = name.slice(start).split(".");
  if (segments.length < 2 || segments.some((segment) => !segment)) return [];
  return segments.slice(1).map((_, i) => `${prefix}…${segments.slice(i + 1).join(".")}`);
}

/** The longest of `forms` whose width fits `room`, else the shortest (which CSS then ends in an ellipsis). */
export function fitted(forms: readonly string[], room: number, width: (text: string) => number): string {
  return forms.find((form) => width(form) <= room + 0.5) ?? forms[forms.length - 1] ?? "";
}

let canvas: HTMLCanvasElement | null = null;
/** How wide `text` is in the font of `element`; null where the page can't measure (tests without a canvas). */
export function measurer(element: HTMLElement): ((text: string) => number) | null {
  canvas ??= document.createElement("canvas");
  let context: CanvasRenderingContext2D | null = null;
  try {
    context = canvas.getContext("2d");
  } catch {
    return null;
  }
  if (!context) return null;
  const style = getComputedStyle(element);
  context.font = style.font || `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
  const ctx = context;
  return (text) => ctx.measureText(text).width;
}

export function FittedName({
  text,
  className,
  wrap = false,
}: Readonly<{ text: string; className?: string; wrap?: boolean }>) {
  const ref = useRef<HTMLSpanElement>(null);
  const [shown, setShown] = useState(text);
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element || wrap) return;
    const forms = [text, ...shorterForms(text)];
    const refit = () => {
      // Nothing to fit before layout (or in a test page without one).
      const room = element.clientWidth;
      const width = room ? measurer(element) : null;
      setShown(width ? fitted(forms, room, width) : text);
    };
    refit();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(refit);
    observer.observe(element);
    return () => observer.disconnect();
  }, [text, wrap]);
  if (wrap)
    return (
      <span ref={ref} title={text} data-fitted-name="" className={cn("block min-w-0", className)}>
        <span title={text} className="line-clamp-2 [overflow-wrap:anywhere]">
          {text}
        </span>
      </span>
    );
  const short = shown !== text;
  return (
    <span ref={ref} title={text} data-fitted-name="" className={cn("block min-w-0 truncate", className)}>
      <span aria-hidden={short || undefined}>{shown}</span>
      {short && <span className="sr-only">{text}</span>}
    </span>
  );
}
