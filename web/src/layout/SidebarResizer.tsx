import { type KeyboardEvent, type PointerEvent, useEffect, useRef } from "react";
import { t } from "@/i18n";
import { SIDEBAR_DEFAULT, SIDEBAR_MIN, SIDEBAR_STEP, SIDEBAR_STEP_LARGE } from "@/lib/sidebarWidth";
import { cn } from "@/lib/utils";

/**
 * The draggable divider on a column's inner edge: a separator with a wide hit area and a 1 px line. By default the
 * right sidebar's, on its left; `edge="right"` is the left column's.
 * `onChange(width, final)` gets live widths while dragging (`final` false) and the settled one to remember (`final` true).
 */
export function SidebarResizer({
  width,
  max,
  onChange,
  edge = "left",
  label = t("workspace.resize"),
  min = SIDEBAR_MIN,
  initial = SIDEBAR_DEFAULT,
}: {
  width: number;
  max: number;
  edge?: "left" | "right";
  label?: string;
  min?: number;
  /** What a double click brings back. */
  initial?: number;
  onChange: (width: number, final: boolean) => void;
}) {
  const drag = useRef<{ x: number; width: number; id: number } | null>(null);
  const frame = useRef(0);
  const latest = useRef(width);
  latest.current = width;
  useEffect(
    () => () => {
      cancelAnimationFrame(frame.current);
      delete document.documentElement.dataset.sidebarResizing;
    },
    [],
  );

  /** Pulled to the right, a column with its edge on the left gets narrower. */
  const outward = edge === "left" ? -1 : 1;
  const move = (event: PointerEvent<HTMLDivElement>) => {
    const start = drag.current;
    if (!start || event.pointerId !== start.id) return;
    const next = start.width + (event.clientX - start.x) * outward;
    cancelAnimationFrame(frame.current);
    frame.current = requestAnimationFrame(() => onChange(next, false));
    latest.current = next;
  };
  const end = (event: PointerEvent<HTMLDivElement>, keep: boolean) => {
    const start = drag.current;
    if (!start || event.pointerId !== start.id) return;
    drag.current = null;
    cancelAnimationFrame(frame.current);
    delete document.documentElement.dataset.sidebarResizing;
    if (event.currentTarget.hasPointerCapture(start.id)) event.currentTarget.releasePointerCapture(start.id);
    onChange(keep ? latest.current : start.width, true);
  };
  const key = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.shiftKey ? SIDEBAR_STEP_LARGE : SIDEBAR_STEP;
    const next =
      event.key === "ArrowLeft"
        ? width - step * outward
        : event.key === "ArrowRight"
          ? width + step * outward
          : event.key === "Home"
            ? min
            : event.key === "End"
              ? max
              : null;
    if (next === null) return;
    event.preventDefault();
    onChange(next, true);
  };

  return (
    // biome-ignore lint/a11y/useSemanticElements: a window splitter is a focusable separator, not an <hr>.
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={Math.round(width)}
      aria-valuemin={Math.round(min)}
      aria-valuemax={Math.round(max)}
      tabIndex={0}
      data-sidebar-resizer=""
      // Its line draws the ring: an outline around the hit area would be two more lines.
      data-focus-ring="parent"
      onKeyDown={key}
      onDoubleClick={() => onChange(initial, true)}
      onPointerDown={(event) => {
        if (event.pointerType === "mouse" && event.button !== 0) return;
        event.preventDefault();
        event.currentTarget.setPointerCapture(event.pointerId);
        drag.current = { x: event.clientX, width, id: event.pointerId };
        latest.current = width;
        document.documentElement.dataset.sidebarResizing = "";
      }}
      onPointerMove={move}
      onPointerUp={(event) => end(event, true)}
      onPointerCancel={(event) => end(event, false)}
      onLostPointerCapture={(event) => end(event, true)}
      className={cn(
        "group absolute inset-y-0 z-20 w-3 cursor-col-resize touch-none outline-none",
        edge === "left" ? "-left-1.5" : "-right-1.5",
      )}
    >
      <span
        aria-hidden="true"
        className="absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-transparent transition-colors group-hover:bg-primary/60 group-focus-visible:bg-primary group-focus-visible:shadow-[0_0_0_2px_var(--color-primary)] motion-reduce:transition-none"
      />
    </div>
  );
}
