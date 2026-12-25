// The picker: a quiet frame follows the pointer and says in plain words what is under it. Nothing below hears the
// pointer or a key while it is on, so choosing a button never presses it. The keys alone reach everything too: up and
// down go to what is around and inside, left and right to what stands beside; Tab stays in the bar. With a mouse a
// sheet of glass lies over the page (it also covers frames and switched-off buttons); a finger must still scroll, so
// for touch the glass lets it through and only the tap is caught.
import { Check, ChevronDown, ChevronUp, ListChecks, X } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { viewportBounds } from "@/lib/viewport";
import { useTopLayer } from "./layer";
import { besideOf, firstIn, nameOf, OWN, stopsFrom } from "./names";
import { shownOnTop } from "./onTop";

/** What the pointer and its clicks are called; while the picker is on, none of them reaches the page. */
const POINTER = [
  "pointerdown",
  "pointerup",
  "pointermove",
  "pointerover",
  "pointerout",
  "mousedown",
  "mouseup",
  "mousemove",
  "mouseover",
  "mouseout",
  "click",
  "auxclick",
  "dblclick",
  "contextmenu",
  "touchstart",
  "touchend",
  "dragstart",
] as const;
/** A finger that moved further than this scrolls. */
const TAP = 10;

type Chosen = { stops: Element[]; at: number };

/** The element at a place of the window, also one that is switched off and lets the pointer through. */
function hitAt(x: number, y: number): Element | null {
  const hit = document.elementsFromPoint(x, y).find((element) => !element.closest(OWN));
  if (!hit) return null;
  const off = [...hit.querySelectorAll(":disabled")].findLast((element) => {
    const box = element.getBoundingClientRect();
    return x >= box.left && x <= box.right && y >= box.top && y <= box.bottom;
  });
  return off ?? hit;
}

/** The nearest box around `element` that can scroll this way. */
function scrollerOf(element: Element | null, x: number, y: number): Element | null {
  for (let at = element; at; at = at.parentElement) {
    const { overflowX, overflowY } = getComputedStyle(at);
    const scrolls = (overflow: string) => overflow === "auto" || overflow === "scroll";
    if (y && scrolls(overflowY) && at.scrollHeight > at.clientHeight) return at;
    if (x && scrolls(overflowX) && at.scrollWidth > at.clientWidth) return at;
  }
  return document.scrollingElement;
}

const KEYS = ["keydown", "keypress", "keyup"] as const;

type Ways = { onChoose: (element: Element) => void; onEnd: () => void; onList: () => void };

export function Picker({ onChoose, onEnd, onList }: Readonly<Ways>) {
  const layer = useTopLayer();
  const [touch, setTouch] = useState(() => window.matchMedia("(pointer: coarse)").matches);
  const [chosen, setChosen] = useState<Chosen | null>(null);
  const [box, setBox] = useState<DOMRect | null>(null);
  const pane = useRef<HTMLDivElement>(null);
  const latest = useRef({ chosen, touch, onChoose, layer });
  latest.current = { chosen, touch, onChoose, layer };
  const element = chosen?.stops[chosen.at] ?? null;
  usePaneFocus({ open: true, pane, onClose: onEnd });

  const measure = useCallback(() => {
    const { chosen: now } = latest.current;
    setBox(now?.stops[now.at]?.getBoundingClientRect() ?? null);
  }, []);
  // biome-ignore lint/correctness/useExhaustiveDependencies: another element is another place
  useLayoutEffect(measure, [element]);
  const mark = useCallback((hit: Element | null) => {
    if (!hit) return;
    const stops = stopsFrom(hit);
    // The same element under a moving pointer keeps the wider part the person went to.
    if (latest.current.chosen?.stops[0] !== stops[0]) setChosen({ stops, at: 0 });
  }, []);
  const step = useCallback((by: number) => {
    const { chosen: now } = latest.current;
    const inside = now && by < 0 && now.at === 0 && now.stops[0] ? firstIn(now.stops[0]) : null;
    if (inside) setChosen({ stops: stopsFrom(inside), at: 0 });
    else if (now) setChosen({ ...now, at: Math.max(0, Math.min(now.stops.length - 1, now.at + by)) });
  }, []);
  const beside = useCallback((by: 1 | -1) => {
    const { chosen: now, layer: page } = latest.current;
    const stop = now?.stops[now.at];
    const next = stop && besideOf(stop, now.stops[now.at + 1] ?? page, by);
    if (!next) return;
    next.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "instant" });
    setChosen({ stops: stopsFrom(next), at: 0 });
  }, []);
  const choose = useCallback(() => {
    const { chosen: now } = latest.current;
    const picked = now?.stops[now.at];
    if (picked) latest.current.onChoose(picked);
  }, []);

  // Started from the keyboard there is no pointer yet: begin at the middle of what is on top, now or once a dialog
  // opened or closed. The bar went there too and takes the keys again.
  // biome-ignore lint/correctness/useExhaustiveDependencies: another layer is another place to begin
  useEffect(() => {
    const view = viewportBounds();
    mark(hitAt(view.left + view.width / 2, view.top + view.height / 3));
    if (!pane.current?.contains(document.activeElement)) pane.current?.focus({ preventScroll: true });
  }, [mark, layer]);

  useEffect(() => {
    let frame = 0;
    let down: { x: number; y: number; moved: boolean } | null = null;
    const own = (event: Event) => event.target instanceof Element && event.target.closest("[data-point-bar]");
    const onPointer = (event: Event) => {
      if (own(event)) return;
      event.stopImmediatePropagation();
      if (event.type === "mousedown" || event.type === "click" || event.type === "contextmenu") event.preventDefault();
      if (event instanceof PointerEvent) {
        const finger = event.pointerType === "touch";
        if (event.type !== "pointerout" && finger !== latest.current.touch) setTouch(finger);
        if (finger) onFinger(event);
        else onMouse(event);
      }
      // The browser would make a click of a tap: a field would open the keyboard.
      if (event.type === "touchend" && down === null && event.cancelable) event.preventDefault();
    };
    let last = "";
    const onMouse = (event: PointerEvent) => {
      if (event.type === "pointermove") {
        const { clientX, clientY } = event;
        // The page scrolled under a pointer that lies still: the keys chose something, and that stays.
        if (last === `${clientX} ${clientY}`) return;
        last = `${clientX} ${clientY}`;
        cancelAnimationFrame(frame);
        frame = requestAnimationFrame(() => mark(hitAt(clientX, clientY)));
      } else if (event.type === "pointerup" && event.button === 0) {
        cancelAnimationFrame(frame);
        mark(hitAt(event.clientX, event.clientY));
        // After this press, and what it still sends, has passed.
        setTimeout(choose);
      }
    };
    const onFinger = (event: PointerEvent) => {
      if (event.type === "pointerdown") down = { x: event.clientX, y: event.clientY, moved: false };
      else if (event.type === "pointermove" && down)
        down.moved ||= Math.hypot(event.clientX - down.x, event.clientY - down.y) > TAP;
      else if (event.type === "pointerup" && down) {
        const tapped = !down.moved;
        down = null;
        if (!tapped) return;
        const hit = hitAt(event.clientX, event.clientY);
        const { chosen: now } = latest.current;
        const marked = now?.stops[now.at];
        // The second tap on what is marked, or anywhere in it once the person went wider, chooses it.
        if (
          hit &&
          marked &&
          latest.current.chosen &&
          (stopsFrom(hit)[0] === marked || (now.at > 0 && marked.contains(hit)))
        )
          setTimeout(choose);
        else mark(hit);
      }
    };
    const onWheel = (event: WheelEvent) => {
      if (own(event) || latest.current.touch) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      const line = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? 16 : 1;
      scrollerOf(hitAt(event.clientX, event.clientY), event.deltaX, event.deltaY)?.scrollBy({
        left: event.deltaX * line,
        top: event.deltaY * line,
        behavior: "instant",
      });
    };
    const tab = (back: boolean) => {
      const buttons = [...(pane.current?.querySelectorAll<HTMLElement>("button:not(:disabled)") ?? [])];
      const at = buttons.indexOf(document.activeElement as HTMLElement);
      buttons.at(back ? (at < 0 ? -1 : at - 1) : (at + 1) % buttons.length)?.focus();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") return; // Ends it: usePaneFocus.
      event.stopImmediatePropagation();
      // The browser's own shortcuts stay; Enter and Space on a button of the bar press that button.
      if (event.metaKey || event.ctrlKey || event.altKey || /^F\d+$/.test(event.key)) return;
      if ((event.key === "Enter" || event.key === " ") && document.activeElement?.closest("[data-point-bar] button"))
        return;
      event.preventDefault();
      if (event.type !== "keydown") return;
      if (event.key === "ArrowUp") step(1);
      else if (event.key === "ArrowDown") step(-1);
      else if (event.key === "ArrowLeft") beside(-1);
      else if (event.key === "ArrowRight") beside(1);
      else if (event.key === "Tab") tab(event.shiftKey);
      // Still held down from what started the picker, Enter chooses nothing.
      else if (event.key === "Enter" && !event.repeat) choose();
    };
    for (const type of POINTER) window.addEventListener(type, onPointer, { capture: true, passive: false });
    window.addEventListener("wheel", onWheel, { capture: true, passive: false });
    for (const type of KEYS) window.addEventListener(type, onKey, true);
    window.addEventListener("scroll", measure, true);
    window.addEventListener("resize", measure);
    return () => {
      cancelAnimationFrame(frame);
      for (const type of POINTER) window.removeEventListener(type, onPointer, true);
      window.removeEventListener("wheel", onWheel, true);
      for (const type of KEYS) window.removeEventListener(type, onKey, true);
      window.removeEventListener("scroll", measure, true);
      window.removeEventListener("resize", measure);
    };
  }, [mark, step, beside, choose, measure]);

  const name = element ? nameOf(element) : "";
  const view = viewportBounds();
  // Near the lower edge of the window the frame may be under the bar: the bar then stands at the top.
  const high = box !== null && touch && box.top > view.top + view.height / 2;
  const above = box !== null && box.top - view.top > 34;
  return createPortal(
    <div
      ref={shownOnTop}
      data-point="picker"
      className="m-0 size-0 overflow-visible border-0 bg-transparent p-0 text-foreground"
    >
      <div
        aria-hidden
        data-point-glass=""
        className={cn("fixed inset-0 z-(--layer-point) cursor-crosshair", touch && "pointer-events-none")}
      />
      {box && (
        <div
          aria-hidden
          data-point-frame=""
          className="pointer-events-none fixed top-0 left-0 z-(--layer-point) rounded-md bg-primary/10 ring-2 ring-primary motion-safe:transition-[translate,width,height] motion-safe:duration-100"
          style={{ translate: `${box.left - 2}px ${box.top - 2}px`, width: box.width + 4, height: box.height + 4 }}
        >
          <span
            className={cn(
              "absolute left-0 max-w-[min(20rem,calc(var(--hz-viewport-width,100vw)-1rem))] truncate rounded-md bg-primary px-2 py-1 text-xs font-medium whitespace-nowrap text-primary-foreground shadow",
              above ? "bottom-full mb-1" : "top-1 ml-1",
            )}
          >
            {name}
          </span>
        </div>
      )}
      <div
        ref={pane}
        tabIndex={-1}
        data-point-bar=""
        // It holds the focus for the keys; the frame shows where the person is.
        data-focus-ring="parent"
        role="dialog"
        aria-label={t("point.pick")}
        className={cn(
          "fixed left-1/2 z-(--layer-point) flex w-max max-w-[calc(var(--hz-viewport-width,100vw)-1rem)] -translate-x-1/2 items-center gap-1 rounded-xl border border-border bg-popover p-1.5 pl-3 text-sm shadow-xl outline-none",
          high
            ? "top-[calc(0.5rem+var(--hz-viewport-safe-top,0px))]"
            : // Above the footer: its items can be pointed at too.
              "bottom-[calc(3.75rem+var(--hz-viewport-safe-bottom,0px))]",
        )}
      >
        <div className="mr-2 min-w-0">
          <p className="font-medium">{t(touch ? "point.pick.touch" : "point.pick.mouse")}</p>
          {!touch && <p className="truncate text-xs text-muted-foreground">{t("point.pick.keys")}</p>}
          <p role="status" className="sr-only">
            {name}
          </p>
        </div>
        {!touch && (
          <Button size="sm" variant="ghost" className="shrink-0" onClick={onList}>
            <ListChecks aria-hidden />
            {t("point.list")}
          </Button>
        )}
        {touch && (
          <Button
            size="icon"
            variant="ghost"
            className="size-11 shrink-0"
            aria-label={t("point.pick.wider")}
            title={t("point.pick.wider")}
            onClick={() => step(1)}
          >
            <ChevronUp aria-hidden />
          </Button>
        )}
        {touch && chosen !== null && chosen.at > 0 && (
          <Button
            size="icon"
            variant="ghost"
            className="size-11 shrink-0"
            aria-label={t("point.pick.narrower")}
            title={t("point.pick.narrower")}
            onClick={() => step(-1)}
          >
            <ChevronDown aria-hidden />
          </Button>
        )}
        {touch && (
          <Button
            size="icon"
            className="size-11 shrink-0"
            disabled={!element}
            aria-label={t("point.pick.this")}
            title={t("point.pick.this")}
            onClick={choose}
          >
            <Check aria-hidden />
          </Button>
        )}
        <Button
          size="icon"
          variant="ghost"
          className="shrink-0 pointer-coarse:size-11"
          aria-label={t("point.pick.end")}
          title={t("point.pick.end")}
          onClick={onEnd}
        >
          <X aria-hidden />
        </Button>
      </div>
    </div>,
    layer,
  );
}
