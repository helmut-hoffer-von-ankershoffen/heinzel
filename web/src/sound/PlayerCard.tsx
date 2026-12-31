// The stream's mini-player card, docked or floating (see dock.ts). The card always lives in document.body, so docking
// and popping out never move it in the DOM: a moved iframe reloads and the stream would restart. Docked it is laid
// over the sidebar's dock slot (its position and width follow the slot, and the slot keeps the card's height, so
// nothing overlaps); floating it is a card over the content that can be dragged, moved with the arrow keys, and
// snapped back by letting go near the dock spot. In the collapsed rail the docked card is hidden, with playback
// controlled by the rail button; the same iframe remains mounted when the full sidebar returns. Its close button
// minimizes it the same way: hidden, still mounted and playing, until the speaker button brings it back.
import {
  ExternalLink,
  GripHorizontal,
  Maximize2,
  Minimize2,
  MoveDiagonal2,
  PanelLeftClose,
  PanelLeftOpen,
  Share,
  X,
} from "lucide-react";
import {
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { PaneAction } from "@/components/PaneActions";
import { PublicMediaLink } from "@/components/public-media-link";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { clampToWindow } from "@/lib/placement";
import { cn } from "@/lib/utils";
import { viewportBounds, watchViewport } from "@/lib/viewport";
import {
  mountCard,
  nearSlot,
  setDocked,
  setFloating,
  setFloatingWidth,
  setMinimized,
  setPhoneDocked,
  setYoutubeCard,
  showDrawer,
  useDockPref,
  useDockSlot,
  useDrawerSlot,
} from "./dock";
import { shareLink } from "./share";
import { stop } from "./store";
import { useAlbumSurface, workspacePoint, workspaceRect } from "./useAlbumSurface";

// 480px of video plus the floating card's borders: 16:9 clears YouTube's 200px minimum height.
const WIDTH = 482;
const HEADER = 44;
/** Movement under this many pixels is a click, not a drag. */
const DRAG_PX = 6;
const STEP = 16;
/** The narrowest a floating card is resized to: the provider's 200px minimum plus its borders. */
export const MIN_WIDTH = 202;
/** In the phone app, album cards stay this wide where the window allows: narrower, the playback row wraps and the title is lost. */
export const MIN_ART_WIDTH = 280;
/** Shorter than this (a landscape phone) the drawer has no room for a player. */
const PHONE_DOCK_MIN_HEIGHT = 500;
/** The drawer is wide enough for YouTube's 200px minimum height from this window width. */
const PHONE_YOUTUBE_MIN_WIDTH = 357;
/** The widest: beyond this the card covers the content it accompanies. */
export const MAX_WIDTH = 960;
/** Media keep their aspect, so height follows width; a resize stops where the card would leave the window. */
export function resizedWidth(
  wanted: number,
  card: { width: number; height: number },
  viewport: { width: number; height: number },
): number {
  const widest = Math.max(1, Math.min(MAX_WIDTH, viewport.width));
  const narrowest = Math.min(MIN_WIDTH, widest);
  // Height grows with width (artwork and video are aspect-locked); keep the whole card inside the window.
  const tallest = card.width > 0 && card.height > 0 ? (card.width * viewport.height) / card.height : widest;
  const grow = wanted > card.width ? Math.max(card.width, Math.min(widest, tallest)) : widest;
  return Math.round(Math.max(narrowest, Math.min(wanted, grow)));
}

type Props = {
  title: string;
  /** The video on YouTube, the one host with a page to open. */
  watchUrl?: string;
  sourceUrl?: string;
  /** What `sourceUrl` opens, as its tooltip, where that is more than the host's own page. */
  sourceTitle?: string;
  youtube?: boolean;
  /** Where the sound comes from. */
  host: string;
  children: ReactNode;
  artwork?: ReactNode;
  headerAction?: ReactNode;
  chromeIntent?: { action: string; value?: number; x?: number; y?: number };
  /** What the Share button sends: the current track's public page. No button without it. */
  share?: { title: string; url: string };
};

export function PlayerCard({
  title,
  watchUrl,
  sourceUrl,
  sourceTitle,
  youtube = false,
  host,
  children,
  artwork,
  headerAction,
  chromeIntent,
  share,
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
  const compactRail = registeredSlot?.dataset.soundCompact === "true" && !registeredSlot.hidden ? registeredSlot : null;
  const drawerSlot = useDrawerSlot();
  // The phone shell keeps a hidden slot; its visible one exists only while the drawer is open.
  const phone = registeredSlot?.hidden === true;
  const slot = phone ? drawerSlot : registeredSlot;
  const docked = phone ? pref.phone : pref.docked && slot !== null;
  const compact = docked && (slot === null || slot.dataset.soundCompact === "true");
  const hidden = compact || pref.minimized;
  const dockable = phone
    ? viewport.height >= PHONE_DOCK_MIN_HEIGHT && (!youtube || viewport.width >= PHONE_YOUTUBE_MIN_WIDTH)
    : slot !== null;
  useLayoutEffect(mountCard, []);
  const dock = () => {
    if (!phone) return setDocked(true);
    setPhoneDocked(true);
    showDrawer(true);
  };
  const card = useRef<HTMLElement>(null);
  const portal = useAlbumSurface(card, Boolean(artwork), !docked && !hidden);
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
    if (!docked || hidden || !slot || !element) return;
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
  }, [docked, hidden, slot]);

  // The top bar's lower edge: the floating card stays below it.
  const [bandTop, setBandTop] = useState(0);
  // The height of a phone's bar at the bottom, 0 without one: the card stays above that too.
  const [bandEnd, setBandEnd] = useState(0);
  const noteBand = useCallback((band: { top: number; height: number }) => {
    const bounds = viewportBounds();
    setBandTop(band.top);
    setBandEnd(Math.max(0, bounds.top + bounds.height - band.top - band.height));
  }, []);
  const initialPosition = pref.x === null || pref.y === null;
  // Where a card that a person placed stands now: there, or as near as a bar or a small window lets it. It goes back
  // when they do, so the place itself is never written over.
  const [place, setPlace] = useState<{ x: number; y: number } | null>(null);
  const placed = pref.x === null || pref.y === null ? null : (place ?? { x: pref.x, y: pref.y });
  useLayoutEffect(() => {
    // Minimized, the card has no box to measure. A phone has its own choice between the drawer and floating.
    if (pref.minimized || (phone ? pref.phone : pref.docked)) return;
    const keepVisible = () => {
      const rect = workspaceRect(card.current);
      if (!rect) return;
      const band = playerBand();
      noteBand(band);
      // The initial anchor follows the viewport and player size until the person moves it.
      if (pref.x === null || pref.y === null) return;
      const next = clampToWindow(pref.x, pref.y, rect, band);
      setPlace((was) => (was?.x === next.x && was.y === next.y ? was : next));
    };
    keepVisible();
    const unwatch = watchBand(keepVisible);
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(keepVisible);
    if (card.current) observer?.observe(card.current);
    return () => {
      unwatch();
      observer?.disconnect();
    };
  }, [pref.minimized, pref.docked, pref.phone, pref.x, pref.y, phone, noteBand]);

  const size = () => {
    const rect = workspaceRect(card.current);
    return { width: rect?.width || WIDTH, height: rect?.height || HEADER };
  };
  const floatAt = (x: number, y: number) => {
    const at = clampToWindow(x, y, size(), playerBand());
    setFloating(at.x, at.y);
  };

  const down = (event: PointerEvent<HTMLElement>) => {
    if (!event.currentTarget.contains(event.target as Node)) return;
    const action = (event.target as Element).closest("a,button");
    if (action && !action.hasAttribute("data-player-drag-handle")) return;
    const rect = workspaceRect(card.current);
    drag.current = {
      ...workspacePoint(event.currentTarget, event.clientX, event.clientY),
      left: rect?.left ?? 0,
      top: rect?.top ?? 0,
      moved: false,
    };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };
  const move = (event: PointerEvent<HTMLElement>) => {
    const d = drag.current;
    if (!d) return;
    const point = workspacePoint(event.currentTarget, event.clientX, event.clientY);
    const dx = point.x - d.x;
    const dy = point.y - d.y;
    if (!d.moved && Math.hypot(dx, dy) < DRAG_PX) return;
    d.moved = true;
    setOffset({ dx, dy });
  };
  const up = (event: PointerEvent<HTMLElement>) => {
    const d = drag.current;
    drag.current = null;
    setOffset(null);
    if (!d?.moved) return;
    const point = workspacePoint(event.currentTarget, event.clientX, event.clientY);
    const x = d.left + point.x - d.x;
    const y = d.top + point.y - d.y;
    const spot = slot?.getBoundingClientRect();
    if (!docked) {
      if (spot && nearSlot(x, y, spot)) setDocked(true);
      else floatAt(x, y);
    } else {
      floatAt(x, y); // pulled out of the sidebar: it floats where it was dropped
      if (phone) showDrawer(false);
    }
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
    const rect = workspaceRect(card.current);
    floatAt((placed?.x ?? rect?.left ?? 0) + by[0], (placed?.y ?? rect?.top ?? 0) + by[1]);
  };

  const resizing = useRef<{ x: number; y: number; width: number; height: number } | null>(null);
  const cardSize = () => {
    const rect = workspaceRect(card.current);
    return { width: rect?.width || geometry.width, height: rect?.height || HEADER };
  };
  const floor = phone && artwork ? Math.min(MIN_ART_WIDTH, viewport.width) : 0;
  const resizeTo = (wanted: number) => setFloatingWidth(Math.max(floor, resizedWidth(wanted, cardSize(), viewport)));
  const resizeDown = (edge: "x" | "y" | "xy") => (event: PointerEvent<HTMLElement>) => {
    event.preventDefault();
    event.stopPropagation();
    const now = cardSize();
    const point = workspacePoint(event.currentTarget, event.clientX, event.clientY);
    resizing.current = {
      x: edge === "y" ? Number.NaN : point.x,
      y: edge === "x" ? Number.NaN : point.y,
      ...now,
    };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };
  const resizeMove = (event: PointerEvent<HTMLElement>) => {
    const r = resizing.current;
    if (!r) return;
    const point = workspacePoint(event.currentTarget, event.clientX, event.clientY);
    const byX = Number.isNaN(r.x) ? 0 : point.x - r.x;
    // Dragging down grows the card by the same proportion as its aspect.
    const byY = Number.isNaN(r.y) ? 0 : ((point.y - r.y) * r.width) / Math.max(1, r.height);
    const by = Math.abs(byX) >= Math.abs(byY) ? byX : byY;
    setFloatingWidth(Math.max(floor, resizedWidth(r.width + by, { width: r.width, height: r.height }, viewport)));
  };
  const resizeUp = () => {
    resizing.current = null;
  };
  const resizeKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const step = event.shiftKey ? STEP * 4 : STEP;
    const by: Record<string, number> = { ArrowLeft: -step, ArrowUp: -step, ArrowRight: step, ArrowDown: step };
    const delta = by[event.key];
    if (event.key === "Home") resizeTo(MIN_WIDTH);
    else if (event.key === "End") resizeTo(MAX_WIDTH);
    else if (delta !== undefined) resizeTo(cardSize().width + delta);
    else return;
    event.preventDefault();
  };
  const edges = {
    onPointerMove: resizeMove,
    onPointerUp: resizeUp,
    onPointerCancel: resizeUp,
  };

  const handleChromeIntent = useEffectEvent((intent: NonNullable<Props["chromeIntent"]>) => {
    if (intent.action === "close") setMinimized(true);
    if (intent.action === "redock") setDocked(true);
    if (intent.action === "resize" && intent.value !== undefined) resizeTo(intent.value);
    if (intent.action === "place" && intent.x !== undefined && intent.y !== undefined) floatAt(intent.x, intent.y);
    if (intent.action === "move") {
      const rect = workspaceRect(card.current);
      if (rect) floatAt(rect.left + (intent.x ?? 0), rect.top + (intent.y ?? 0));
    }
  });
  useEffect(() => {
    if (chromeIntent) handleChromeIntent(chromeIntent);
  }, [chromeIntent]);

  // Floating, the card is narrowed until its media fits the window's height too (measured: the chrome around the
  // media varies with the title, the controls and the help line).
  const [heightCap, setHeightCap] = useState<number | null>(null);
  const [cardHeight, setCardHeight] = useState<number | null>(null);
  const [footerInset, setFooterInset] = useState(0);
  const requested = pref.width ?? WIDTH;
  const geometry = floatingPlayerGeometry(viewport.width, Math.max(floor, Math.min(requested, heightCap ?? requested)));
  useLayoutEffect(() => {
    if (docked) {
      setHeightCap(null);
      return;
    }
    const measure = () => {
      const element = card.current;
      // The compact rail stacks its footer controls vertically. Its dock slot marks their top edge.
      const railBox = compactRail?.getBoundingClientRect();
      const bounds = viewportBounds();
      setFooterInset(railBox && railBox.bottom > bounds.top ? bounds.top + bounds.height - railBox.bottom + 8 : 0);
      const stage = element?.querySelector<HTMLElement>("[data-player-stage]");
      if (!element || !stage) return setHeightCap(null);
      const width = stage.getBoundingClientRect().width;
      const mediaHeight = stage.getBoundingClientRect().height;
      // The card's full content height, even where its max-height clips and scrolls it.
      const cardHeight = element.scrollHeight;
      if (!(width > 0) || !(mediaHeight > 0)) return;
      setCardHeight(cardHeight);
      const band = playerBand();
      noteBand(band);
      const fit = fitFloatingWidth({
        width: element.getBoundingClientRect().width,
        cardHeight,
        mediaHeight,
        viewportHeight: band.height,
        aspect: width / mediaHeight,
        minMediaHeight: stage.querySelector("iframe") ? MIN_MEDIA_HEIGHT : MIN_ART_HEIGHT,
      });
      setHeightCap((was) =>
        fit < element.getBoundingClientRect().width - 0.5 || was !== null ? Math.max(fit, 1) : was,
      );
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    if (card.current) observer?.observe(card.current);
    if (compactRail?.nextElementSibling) observer?.observe(compactRail.nextElementSibling);
    const unwatch = watchBand(measure);
    return () => {
      observer?.disconnect();
      unwatch();
    };
  }, [docked, compactRail, noteBand]);
  // The first place is above the bottom bar; a card too tall for that (a landscape phone) moves down toward the margin,
  // never up over the top bar and never onto a phone's bar with the navigation.
  const bottom = Math.max(
    bandEnd + 8,
    Math.min(
      Math.max(footerInset, Math.min(68, viewport.height / 6)),
      viewport.height - bandTop - 8 - (cardHeight ?? 0),
    ),
  );
  // When the short window leaves too little room above the compact footer, float beside it.
  const space = viewport.width - geometry.width;
  const initialLeft = compactRail && bottom < footerInset ? Math.max(0, space - 12) : Math.min(12, space);
  const floatingStyle = placed ? { left: placed.x, top: placed.y } : { left: initialLeft, bottom };
  const maxHeight = Math.max(1, viewport.height - (initialPosition ? bottom : bandEnd) - bandTop - 8);
  const dockedAt = at ?? { left: 0, top: 0, width: WIDTH };
  const narrow = geometry.width < 218;
  const subminimum = !docked && geometry.width < 200;
  useLayoutEffect(() => {
    if (!docked && pref.width !== null && pref.width > geometry.width) setFloatingWidth(geometry.width);
  }, [docked, pref.width, geometry.width]);
  const style = docked
    ? {
        left: dockedAt.left + (offset?.dx ?? 0),
        top: dockedAt.top + (offset?.dy ?? 0),
        width: dockedAt.width,
        // In the drawer the card scrolls rather than push its controls past the account row.
        ...(phone ? { maxHeight: "calc(var(--hz-viewport-height, 100dvh) - 11rem)" } : {}),
      }
    : offset
      ? {
          left: (placed?.x ?? drag.current?.left ?? 0) + offset.dx,
          top: (placed?.y ?? drag.current?.top ?? 0) + offset.dy,
        }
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
      hidden={hidden}
      className={cn(
        "viewport-popover fixed z-(--layer-media) overflow-y-auto bg-popover",
        docked && phone && "z-[calc(var(--layer-popover)-1)]", // above the drawer, which covers the top bar
        docked
          ? "border-t border-border" // the account row's hairline closes it below, so no band or double line follows
          : "w-[482px] max-w-[calc(var(--hz-viewport-width,100vw)-1rem)] rounded-xl border border-border shadow-xl",
      )}
    >
      {/* Keep this wrapper mounted through every mode: moving an iframe would restart playback. Native guests
          outside the viewport are hidden by useNativeSurface; their existing header help remains reachable here. */}
      <div style={subminimum ? { minWidth: 200 } : undefined}>
        {artwork && (
          // Inset from the panel and rounded concentric with it: 8px art corners in the square-edged dock, and in the
          // floating card's 12px corner minus its 4px inset.
          <div className={docked ? "px-2 pt-2" : "px-1 pt-1"}>
            <ArtworkStage className="overflow-hidden rounded-lg">{artwork}</ArtworkStage>
          </div>
        )}
        <header
          onPointerDown={down}
          onPointerMove={move}
          onPointerUp={up}
          onPointerCancel={() => {
            drag.current = null;
            setOffset(null);
          }}
          className="flex cursor-grab touch-none flex-col gap-0.5 px-3 py-1.5 active:cursor-grabbing"
        >
          {/* Share and the window controls sit in one row at the top right, on the album title's line; the title wraps
              to their left, and the byline (and the track name below) keep the card's full width (q0h28). */}
          <div data-player-title-row="" className="flex flex-wrap items-start gap-x-1">
            <p
              title={title}
              // Where the actions would squeeze the title (under 9rem floating, 5.5rem docked), they wrap below it.
              className={cn(
                "flex-1 pt-1.5 text-ui-sm font-medium",
                docked ? "min-w-22" : "min-w-36",
                artwork ? "line-clamp-2" : "truncate",
              )}
            >
              {title}
            </p>
            <div
              data-pane-chrome=""
              // Album cards are wide enough for one row; a video card at its provider minimum may need two.
              className={cn(
                "ml-auto flex max-w-full shrink-0 items-center gap-0.5",
                artwork ? "flex-nowrap" : "flex-wrap",
              )}
            >
              {share && (
                <PaneAction
                  ghost
                  icon={Share}
                  onClick={() => void shareLink(share, card.current?.ownerDocument.defaultView?.navigator)}
                >
                  {t("sound.share")}
                </PaneAction>
              )}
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
                    if (phone) {
                      setPhoneDocked(false);
                      return showDrawer(false);
                    }
                    const rect = workspaceRect(card.current);
                    if (!rect) return setDocked(false);
                    const at = clampToWindow(rect.right + 16, rect.top, size(), playerBand());
                    setFloating(at.x, at.y);
                  }}
                >
                  {t("sound.popOut")}
                </PaneAction>
              ) : (
                dockable && (
                  <PaneAction ghost icon={PanelLeftClose} onClick={dock}>
                    {t("sound.dock")}
                  </PaneAction>
                )
              )}
              {watchUrl && (
                <PaneAction ghost icon={ExternalLink} href={watchUrl} onClick={stop}>
                  {t("sound.openOn", { host: "YouTube" })}
                </PaneAction>
              )}
              <PaneAction ghost icon={X} onClick={() => setMinimized(true)}>
                {t("sound.close")}
              </PaneAction>
            </div>
          </div>
          <div data-player-byline-row="" className="min-w-0">
            <div className="truncate text-xs text-muted-foreground">
              {sourceUrl ? (
                <>
                  By{" "}
                  <PublicMediaLink
                    href={sourceUrl}
                    title={sourceTitle}
                    className="inline-flex max-w-full items-center gap-1"
                  >
                    {host}
                    <ExternalLink aria-hidden className="size-3 shrink-0" />
                  </PublicMediaLink>
                </>
              ) : (
                t("sound.playsFrom", { host })
              )}
            </div>
          </div>
        </header>
        {children}
        {!docked && viewport.width >= 218 && (
          <>
            {/* Window-like resizing: the right and bottom borders drag; the corner is also the keyboard control. */}
            <div
              aria-hidden
              data-player-resize="x"
              className="absolute inset-y-0 right-0 w-1.5 cursor-ew-resize touch-none"
              onPointerDown={resizeDown("x")}
              {...edges}
            />
            <div
              aria-hidden
              data-player-resize="y"
              className="absolute inset-x-0 bottom-0 h-1.5 cursor-ns-resize touch-none"
              onPointerDown={resizeDown("y")}
              {...edges}
            />
            <Button
              type="button"
              variant="ghost"
              size="icon"
              data-player-resize="xy"
              aria-label={t("sound.resize")}
              title={t("sound.resize")}
              className="absolute right-0 bottom-0 grid size-6 cursor-nwse-resize touch-none place-items-center rounded-none rounded-br-xl text-muted-foreground hover:bg-transparent hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring [&_svg]:size-3.5"
              onPointerDown={resizeDown("xy")}
              onKeyDown={resizeKey}
              {...edges}
            >
              <MoveDiagonal2 aria-hidden className="size-3.5 rotate-90" />
            </Button>
          </>
        )}
      </div>
    </section>
  );
  return createPortal(body, portal);
}

/**
 * Where a floating card may be: the visible window below the app's top bar and, on a phone, above the bar at the bottom.
 * Both hold the navigation, "Open navigation" among it, and a card over them would lock the person into the page.
 */
export function playerBand(viewport: { left: number; top: number; width: number; height: number } = viewportBounds()): {
  left: number;
  top: number;
  width: number;
  height: number;
} {
  const bar = typeof document === "undefined" ? null : document.querySelector(".workspace-topbar");
  const box = bar?.getBoundingClientRect();
  const top =
    box && box.height > 0
      ? Math.max(viewport.top, Math.min(box.bottom, viewport.top + viewport.height / 2))
      : viewport.top;
  const end = viewport.top + viewport.height;
  const below =
    typeof document === "undefined" ? null : document.querySelector("[data-phone-navigation], [data-footer-menu]");
  const edge = below?.getBoundingClientRect();
  const bottom = edge && edge.height > 0 ? Math.max(top + 1, Math.min(edge.top, end)) : end;
  return { left: viewport.left, top, width: viewport.width, height: Math.max(1, bottom - top) };
}

/**
 * Calls `update` whenever `playerBand` may have changed: with the window, and with the room between the bars. That room
 * is what changes its size when a bar comes, goes, grows or is moved, as a phone's is by the visualiser's stage that
 * opens below it. The bars themselves keep their size then, so watching them would not tell.
 */
function watchBand(update: () => void): () => void {
  const unwatch = watchViewport(update);
  const room = document.querySelector(".workspace-scroll");
  const observer = typeof ResizeObserver === "undefined" || !room ? null : new ResizeObserver(update);
  if (room) observer?.observe(room);
  return () => {
    unwatch();
    observer?.disconnect();
  };
}

/** The provider's smallest video height (YouTube's 200 px minimum). */
const MIN_MEDIA_HEIGHT = 200;
/**
 * Artwork has no provider minimum, but the album controls below it need about 280 px of width: narrower, they break.
 * A card still too tall for the window then scrolls inside its frame, which stays within the window.
 */
const MIN_ART_HEIGHT = 158;
/**
 * The widest the floating card may be so that the whole card, with its aspect-locked media, fits the window's height
 * (a landscape phone): the media shrinks with the width, the chrome around it stays. Never below the provider's
 * minimum media height; a card without media keeps its width.
 */
export function fitFloatingWidth({
  width,
  cardHeight,
  mediaHeight,
  viewportHeight,
  margin = 8,
  aspect = 16 / 9,
  minMediaHeight = MIN_MEDIA_HEIGHT,
}: {
  width: number;
  cardHeight: number;
  mediaHeight: number;
  viewportHeight: number;
  margin?: number;
  aspect?: number;
  minMediaHeight?: number;
}): number {
  if (!(mediaHeight > 0) || !(width > 0)) return width;
  const chrome = Math.max(0, cardHeight - mediaHeight);
  const room = viewportHeight - 2 * margin - chrome;
  const fitting = room >= minMediaHeight ? Math.floor(room * aspect) : Math.ceil(minMediaHeight * aspect);
  return Math.min(width, fitting);
}

/** Spend margins and borders only when the full provider minimum still fits. */
export function floatingPlayerGeometry(available: number, requestedWidth = WIDTH): { width: number; border: number } {
  const width = Number.isFinite(available) ? Math.max(0, available) : 200;
  const fit = Math.min(width, requestedWidth);
  return { width: fit, border: fit < 202 || width < 218 ? 0 : 1 };
}

/**
 * The artwork or video with a Full screen button at its top left. The same element goes full screen (the browser's
 * element full screen where it exists, else it fills the window), so nothing remounts and playback goes on at the same
 * position; Escape or the button leaves it.
 */
export function ArtworkStage({
  children,
  className,
}: {
  children: ReactNode;
  /** Classes while not full screen: the frame's rounding, a hover group. */
  className?: string;
}) {
  const stage = useRef<HTMLDivElement>(null);
  const [native, setNative] = useState(false);
  const [filled, setFilled] = useState(false);
  const full = native || filled;
  useEffect(() => {
    const element = stage.current;
    const change = () => setNative(Boolean(element) && element?.ownerDocument.fullscreenElement === element);
    element?.addEventListener("fullscreenchange", change);
    document.addEventListener("fullscreenchange", change);
    return () => {
      element?.removeEventListener("fullscreenchange", change);
      document.removeEventListener("fullscreenchange", change);
    };
  }, []);
  useEffect(() => {
    if (!filled) return;
    const key = (event: globalThis.KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      setFilled(false);
    };
    const view = stage.current?.ownerDocument.defaultView ?? window;
    view.addEventListener("keydown", key);
    return () => view.removeEventListener("keydown", key);
  }, [filled]);
  const toggle = () => {
    const element = stage.current;
    if (!element) return;
    if (native) {
      void element.ownerDocument.exitFullscreen?.();
      return;
    }
    if (filled) {
      setFilled(false);
      return;
    }
    if (typeof element.requestFullscreen === "function")
      element.requestFullscreen().catch(() => setFilled(true)); // refused (an iPhone, a policy): fill the window
    else setFilled(true);
  };
  const label = t(full ? "sound.exitFullScreen" : "sound.fullScreen");
  return (
    <div
      ref={stage}
      data-player-stage=""
      data-fullscreen={full ? "true" : undefined}
      className={cn(
        "group/stage relative",
        !full && className,
        full &&
          "flex items-center justify-center bg-black [&>div:first-child]:size-full [&_iframe]:size-full [&_img]:aspect-auto [&_img]:size-full [&_img]:object-contain [&_video]:size-full [&_video]:object-contain",
        filled && "fixed inset-0 z-(--layer-popover)",
      )}
    >
      {children}
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={label}
        title={label}
        onClick={toggle}
        className="absolute top-2 left-2 grid size-8 place-items-center rounded-md bg-black/45 text-white opacity-80 transition-opacity hover:bg-black/45 hover:opacity-100 focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white"
      >
        {full ? <Minimize2 aria-hidden className="size-4" /> : <Maximize2 aria-hidden className="size-4" />}
      </Button>
    </div>
  );
}
