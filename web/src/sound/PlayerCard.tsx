// The stream's mini-player card, docked or floating (see dock.ts). The card always lives in document.body, so docking
// and popping out never move it in the DOM: a moved iframe reloads and the stream would restart. Docked it is laid
// over the sidebar's dock slot (its position and width follow the slot, and the slot keeps the card's height, so
// nothing overlaps); floating it is a card over the content that can be dragged, moved with the arrow keys, and
// snapped back by letting go near the dock spot. In the collapsed rail the docked card is hidden, with playback
// controlled by the rail button; the same iframe remains mounted when the full sidebar returns.
import { ExternalLink, GripHorizontal, PanelLeftClose, PanelLeftOpen, X } from "lucide-react";
import {
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { PaneAction } from "@/components/PaneActions";
import { PublicMediaLink } from "@/components/public-media-link";
import { t } from "@/i18n";
import { clampToWindow } from "@/lib/placement";
import { cn } from "@/lib/utils";
import { viewportBounds, watchViewport } from "@/lib/viewport";
import { nearSlot, setDocked, setFloating, setFloatingWidth, setYoutubeCard, useDockPref, useDockSlot } from "./dock";
import { stop } from "./store";

// 480px of video plus the floating card's borders: 16:9 clears YouTube's 200px minimum height.
const WIDTH = 482;
const HEADER = 44;
/** Movement under this many pixels is a click, not a drag. */
const DRAG_PX = 6;
const STEP = 16;

type Props = {
  title: string;
  /** The video on YouTube, the one host with a page to open. */
  watchUrl?: string;
  sourceUrl?: string;
  youtube?: boolean;
  /** Where the sound comes from. */
  host: string;
  children: ReactNode;
  artwork?: ReactNode;
  headerAction?: ReactNode;
  onClose?: () => void;
  chromeIntent?: { action: string; value?: number; x?: number; y?: number };
};

export function PlayerCard({
  title,
  watchUrl,
  sourceUrl,
  youtube = false,
  host,
  children,
  artwork,
  headerAction,
  onClose = stop,
  chromeIntent,
}: Props) {
  useLayoutEffect(() => {
    if (!youtube) return;
    setYoutubeCard(true);
    return () => setYoutubeCard(false);
  }, [youtube]);
  const [viewport, setViewport] = useState(viewportBounds);
  useLayoutEffect(() => watchViewport(() => setViewport(viewportBounds())), []);
  const pref = useDockPref();
  const registeredSlot = useDockSlot();
  const slot = registeredSlot?.hidden ? null : registeredSlot;
  const docked = pref.docked && slot !== null;
  const compact = docked && slot?.dataset.soundCompact === "true";
  const card = useRef<HTMLElement>(null);
  const drag = useRef<{ x: number; y: number; left: number; top: number; moved: boolean } | null>(null);
  // While dragging: how far the card is from where it began.
  const [offset, setOffset] = useState<{ dx: number; dy: number } | null>(null);
  // Docked: where the dock slot is now; the card is laid over it.
  const [at, setAt] = useState<{ left: number; top: number; width: number } | null>(null);

  useLayoutEffect(() => {
    if (!docked || !slot) {
      setAt(null);
      return;
    }
    const measure = () => {
      const rect = slot.getBoundingClientRect();
      setAt((was) =>
        was && was.left === rect.left && was.top === rect.top && was.width === rect.width
          ? was
          : { left: rect.left, top: rect.top, width: rect.width },
      );
    };
    measure();
    const watch = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    watch?.observe(slot);
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", measure, true);
    document.addEventListener("transitionend", measure, true);
    return () => {
      watch?.disconnect();
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", measure, true);
      document.removeEventListener("transitionend", measure, true);
    };
  }, [docked, slot]);

  // Docked, the slot keeps the card's height, so what follows it in the sidebar stays below the card.
  useLayoutEffect(() => {
    const element = card.current;
    if (!docked || compact || !slot || !element) return;
    const reserve = () => {
      slot.style.height = `${element.offsetHeight}px`;
      // Resizing the slot can move its top as the sidebar's flex navigation gives up space. Read again now,
      // before paint, so the portal card follows the reserved box on its first docked frame.
      const rect = slot.getBoundingClientRect();
      setAt((was) =>
        was && was.left === rect.left && was.top === rect.top && was.width === rect.width
          ? was
          : { left: rect.left, top: rect.top, width: rect.width },
      );
    };
    reserve();
    const watch = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(reserve);
    watch?.observe(element);
    return () => {
      watch?.disconnect();
      slot.style.height = "";
    };
  }, [docked, compact, slot]);

  useLayoutEffect(() => {
    if (pref.docked) return;
    const keepVisible = () => {
      const rect = card.current?.getBoundingClientRect();
      if (!rect) return;
      const next = clampToWindow(rect.left, rect.top, rect);
      if (next.x !== rect.left || next.y !== rect.top) setFloating(next.x, next.y);
    };
    keepVisible();
    const unwatch = watchViewport(keepVisible);
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(keepVisible);
    if (card.current) observer?.observe(card.current);
    return () => {
      unwatch();
      observer?.disconnect();
    };
  }, [pref.docked]);

  const size = () => {
    const rect = card.current?.getBoundingClientRect();
    return { width: rect?.width || WIDTH, height: rect?.height || HEADER };
  };
  const floatAt = (x: number, y: number) => {
    const at = clampToWindow(x, y, size());
    setFloating(at.x, at.y);
  };

  const down = (event: PointerEvent<HTMLElement>) => {
    if (!event.currentTarget.contains(event.target as Node)) return;
    const action = (event.target as Element).closest("a,button");
    if (action && !action.hasAttribute("data-player-drag-handle")) return;
    const rect = card.current?.getBoundingClientRect();
    drag.current = {
      x: event.clientX,
      y: event.clientY,
      left: rect?.left ?? 0,
      top: rect?.top ?? 0,
      moved: false,
    };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };
  const move = (event: PointerEvent<HTMLElement>) => {
    const d = drag.current;
    if (!d) return;
    const dx = event.clientX - d.x;
    const dy = event.clientY - d.y;
    if (!d.moved && Math.hypot(dx, dy) < DRAG_PX) return;
    d.moved = true;
    setOffset({ dx, dy });
  };
  const up = (event: PointerEvent<HTMLElement>) => {
    const d = drag.current;
    drag.current = null;
    setOffset(null);
    if (!d?.moved) return;
    const x = d.left + event.clientX - d.x;
    const y = d.top + event.clientY - d.y;
    const spot = slot?.getBoundingClientRect();
    if (!docked) {
      if (spot && nearSlot(x, y, spot)) setDocked(true);
      else floatAt(x, y);
    } else floatAt(x, y); // pulled out of the sidebar: it floats where it was dropped
  };
  const key = (event: KeyboardEvent<HTMLButtonElement>) => {
    const step = event.shiftKey ? STEP * 4 : STEP;
    const delta: Record<string, [number, number]> = {
      ArrowLeft: [-step, 0],
      ArrowRight: [step, 0],
      ArrowUp: [0, -step],
      ArrowDown: [0, step],
    };
    const by = delta[event.key];
    if (!by) return;
    event.preventDefault();
    const rect = card.current?.getBoundingClientRect();
    floatAt((pref.x ?? rect?.left ?? 0) + by[0], (pref.y ?? rect?.top ?? 0) + by[1]);
  };

  useEffect(() => {
    if (!chromeIntent) return;
    if (chromeIntent.action === "close") onClose();
    if (chromeIntent.action === "redock") setDocked(true);
    if (chromeIntent.action === "resize" && chromeIntent.value !== undefined) setFloatingWidth(chromeIntent.value);
    if (chromeIntent.action === "move") {
      const rect = card.current?.getBoundingClientRect();
      if (rect) {
        const next = clampToWindow(rect.left + (chromeIntent.x ?? 0), rect.top + (chromeIntent.y ?? 0), rect);
        setFloating(next.x, next.y);
      }
    }
  }, [chromeIntent, onClose]);

  const geometry = floatingPlayerGeometry(viewport.width, pref.width ?? WIDTH);
  const initialPosition = pref.x === null || pref.y === null;
  const bottom = Math.min(68, viewport.height / 6);
  const floatingStyle = initialPosition
    ? { left: Math.min(12, viewport.width - geometry.width), bottom }
    : { left: pref.x ?? 0, top: pref.y ?? 0 };
  const maxHeight = initialPosition ? Math.max(1, viewport.height - bottom - HEADER) : viewport.height;
  const dockedAt = at ?? { left: 0, top: 0, width: WIDTH };
  const narrow = geometry.width < 218;
  const subminimum = !docked && geometry.width < 200;
  useLayoutEffect(() => {
    if (!docked && pref.width !== null && pref.width > geometry.width) setFloatingWidth(geometry.width);
  }, [docked, pref.width, geometry.width]);
  const style = docked
    ? { left: dockedAt.left + (offset?.dx ?? 0), top: dockedAt.top + (offset?.dy ?? 0), width: dockedAt.width }
    : offset
      ? { left: (pref.x ?? drag.current?.left ?? 0) + offset.dx, top: (pref.y ?? drag.current?.top ?? 0) + offset.dy }
      : floatingStyle;

  const body = (
    <section
      ref={card}
      aria-label={t("sound.player", { title })}
      data-native-surface-container=""
      data-dock={docked ? "docked" : "floating"}
      tabIndex={subminimum ? 0 : undefined}
      onKeyDown={(event) => {
        // Keep arrow movement on the drag handle; the focused viewport pans the unchanged provider instead.
        if (!subminimum || event.target !== event.currentTarget) return;
        const element = event.currentTarget;
        if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
          event.preventDefault();
          element.scrollLeft += event.key === "ArrowLeft" ? -STEP : STEP;
        } else if (event.key === "Home" || event.key === "End") {
          event.preventDefault();
          element.scrollLeft = event.key === "Home" ? 0 : element.scrollWidth;
        }
      }}
      style={
        docked
          ? style
          : {
              ...style,
              width: geometry.width,
              maxWidth: geometry.width,
              borderWidth: geometry.border,
              maxHeight,
              ...(narrow ? { overflowX: "auto" as const } : {}),
              ...(subminimum ? { maxHeight, overflow: "auto" } : {}),
            }
      }
      hidden={compact}
      className={cn(
        "viewport-popover fixed z-(--layer-media) overflow-y-auto bg-popover",
        docked
          ? "border-t border-border" // the account row's hairline closes it below, so no band or double line follows
          : "w-[482px] max-w-[calc(var(--hz-viewport-width,100vw)-1rem)] rounded-xl border border-border shadow-xl",
      )}
    >
      {/* Keep this wrapper mounted through every mode: moving an iframe would restart playback. Native guests
          outside the viewport are hidden by useNativeSurface; their existing header help remains reachable here. */}
      <div style={subminimum ? { minWidth: 200 } : undefined}>
        {artwork}
        <header
          onPointerDown={down}
          onPointerMove={move}
          onPointerUp={up}
          onPointerCancel={() => {
            drag.current = null;
            setOffset(null);
          }}
          className="flex flex-wrap cursor-grab touch-none items-center gap-1 px-3 py-1.5 active:cursor-grabbing"
        >
          <div className="min-w-0 flex-1">
            <p title={title} className={cn("text-ui-sm font-medium", artwork ? "line-clamp-2" : "truncate")}>
              {title}
            </p>
            <div className="truncate text-xs text-muted-foreground">
              {sourceUrl ? (
                <>
                  By{" "}
                  <PublicMediaLink href={sourceUrl} className="inline-flex max-w-full items-center gap-1">
                    {host}
                    <ExternalLink aria-hidden className="size-3 shrink-0" />
                  </PublicMediaLink>
                </>
              ) : (
                t("sound.playsFrom", { host })
              )}
            </div>
          </div>
          <div data-pane-chrome="" className="flex flex-wrap items-center gap-1.5">
            {headerAction}
            {!docked && (
              <PaneAction ghost icon={GripHorizontal} data-player-drag-handle onKeyDown={key}>
                {t("sound.move")}
              </PaneAction>
            )}
            {docked ? (
              <PaneAction
                ghost
                icon={PanelLeftOpen}
                onClick={() => {
                  const rect = card.current?.getBoundingClientRect();
                  if (!rect) return setDocked(false);
                  const at = clampToWindow(rect.right + 16, rect.top, size());
                  setFloating(at.x, at.y);
                }}
              >
                {t("sound.popOut")}
              </PaneAction>
            ) : (
              slot && (
                <PaneAction ghost icon={PanelLeftClose} onClick={() => setDocked(true)}>
                  {t("sound.dock")}
                </PaneAction>
              )
            )}
            {watchUrl && (
              <PaneAction ghost icon={ExternalLink} href={watchUrl} onClick={stop}>
                {t("sound.openOn", { host: "YouTube" })}
              </PaneAction>
            )}
            <PaneAction ghost icon={X} onClick={onClose}>
              {t("sound.close")}
            </PaneAction>
          </div>
        </header>
        {children}
        {!docked && viewport.width >= 218 && (
          <label className="flex items-center gap-2 px-3 py-1 text-ui-sm">
            {t("sound.playerWidth")}
            <input
              type="range"
              min={Math.min(202, Math.floor(geometry.width))}
              max={Math.floor(viewport.width)}
              value={Math.round(geometry.width)}
              onChange={(event) => setFloatingWidth(event.currentTarget.valueAsNumber)}
              className="min-w-0 flex-1"
            />
          </label>
        )}
      </div>
    </section>
  );
  return createPortal(body, document.body);
}

/** Spend margins and borders only when the full provider minimum still fits. */
export function floatingPlayerGeometry(available: number, requestedWidth = WIDTH): { width: number; border: number } {
  const width = Number.isFinite(available) ? Math.max(0, available) : 200;
  const fit = Math.min(width, requestedWidth);
  return { width: fit, border: fit < 202 || width < 218 ? 0 : 1 };
}
