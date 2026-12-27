// Each control has one stable portal host; moving into More never creates another operation consumer.
import { Ellipsis } from "lucide-react";
import {
  type ComponentPropsWithoutRef,
  createContext,
  type MouseEvent as ReactMouseEvent,
  type ReactNode,
  useCallback,
  useContext,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { placePopover } from "@/lib/placement";
import { cn } from "@/lib/utils";
import { viewportBounds, watchViewport } from "@/lib/viewport";
import { fitFooter, footerWidths, wordWidths } from "./footerFit";

export const FOOTER_MORE = "@more";
export const FOOTER_RELOCATED = "hz:footer-relocated";
/** An item's rank follows its state, and whether its pane is open. */
const MEASURED_ATTRIBUTES = ["data-state", "aria-expanded"];

type Registered = { element: HTMLElement; host: HTMLElement; priority: number; pinned: boolean };
type Layout = { measured: string[]; hidden: string[]; empty: string[]; worded: string[]; width: number };
type Context = Layout & {
  thumb: boolean;
  register: (id: string, item: Registered) => () => void;
  overflowOpen: boolean;
  setOverflowOpen: (open: boolean) => void;
  overflowTarget: HTMLElement | null;
  setOverflowTarget: (element: HTMLElement | null) => void;
};
const FooterContext = createContext<Context | null>(null);
const FooterVisibility = createContext(true);
/** Whether an item stands in the list under More, where a word has room. */
const InMore = createContext(false);
/** The part an item stands in, so that its word asks for its own room. */
const PartId = createContext("");
export const useFooterVisibility = () => useContext(FooterVisibility);
const targets = (element: HTMLElement) => [element, ...element.querySelectorAll("[data-footer-word]")];
/** Opens the More list, when there is a footer to open it in; a no-op otherwise. */
export const useOpenFooterOverflow = () => useContext(FooterContext)?.setOverflowOpen;

export function useFooterLayout() {
  const value = useContext(FooterContext);
  if (!value) throw new Error("Footer controls need FooterLayout");
  return value;
}

/**
 * For a thumb each item is as tall as a phone's bar and wide enough to hit. The size belongs to the item, in the footer
 * and under More alike: measured smaller under More it would fit, come back, be too wide again and leave, without end.
 */
const THUMB = "[&_button]:min-h-11 [&_button]:min-w-9 [&_button]:justify-center";

export function FooterLayout({
  children,
  className,
  thumb = false,
  ...props
}: ComponentPropsWithoutRef<"footer"> & { thumb?: boolean }) {
  const root = useRef<HTMLElement>(null);
  const registered = useRef(new Map<string, Registered>());
  const observer = useRef<ResizeObserver | null>(null);
  const changes = useRef<MutationObserver | null>(null);
  const pending = useRef<number | null>(null);
  const measurement = useRef(() => {});
  const restoreFocus = useRef<string | null>(null);
  const lastFocused = useRef<string | null>(null);
  const [overflowOpen, setOverflowOpen] = useState(false);
  const [overflowTarget, setOverflowTarget] = useState<HTMLElement | null>(null);
  const [layout, setLayout] = useState<Layout>({ measured: [], hidden: [], empty: [], worded: [], width: 0 });
  const queue = useCallback(() => {
    if (pending.current !== null) return;
    pending.current = requestAnimationFrame(() => {
      pending.current = null;
      measurement.current();
    });
  }, []);
  const register = useCallback(
    (id: string, item: Registered) => {
      registered.current.set(id, item);
      for (const element of targets(item.element)) observer.current?.observe(element);
      changes.current?.observe(item.element, {
        subtree: true,
        childList: true,
        attributes: true,
        attributeFilter: MEASURED_ATTRIBUTES,
      });
      queue();
      return () => {
        for (const element of targets(item.element)) observer.current?.unobserve(element);
        registered.current.delete(id);
        queue();
      };
    },
    [queue],
  );
  measurement.current = () => {
    const element = root.current;
    if (!element) return;
    const style = getComputedStyle(element);
    const available =
      element.getBoundingClientRect().width -
      (Number.parseFloat(style.paddingLeft) || 0) -
      (Number.parseFloat(style.paddingRight) || 0) -
      (Number.parseFloat(style.borderLeftWidth) || 0) -
      (Number.parseFloat(style.borderRightWidth) || 0);
    if (available <= 0) return;
    const gap = Number.parseFloat(style.columnGap) || 0;
    // Anchors retain source order when late providers mount or live controls move into the body portal.
    const measured = [...element.querySelectorAll<HTMLElement>("[data-footer-part]")].flatMap((anchor) => {
      const id = anchor.dataset.footerPart;
      const item = id ? registered.current.get(id) : null;
      if (!id || id === FOOTER_MORE || !item) return [];
      const state = item.element.querySelector<HTMLElement>("[data-state]")?.dataset.state;
      const rank = item.priority + (state === "bad" ? 200 : state === "warn" ? 100 : 0);
      // What arrives late may not close what a person is reading: the item of an open pane goes first until the pane
      // closes. A footer of another width (a turned phone) is laid out anew and closes it.
      const reading =
        available === layout.width &&
        !layout.hidden.includes(id) &&
        item.element.querySelector('button[aria-expanded="true"]') !== null;
      return [
        {
          id,
          width: item.element.getBoundingClientRect().width,
          pinned: item.pinned,
          priority: reading ? Number.MAX_SAFE_INTEGER : rank,
          rank,
        },
      ];
    });
    // Names beside icons (FooterWord). Their order goes by what an item says, not by whether its pane is open: the bar
    // must not move under the pointer that opened it.
    const words = measured.flatMap(({ id, width, rank }) => {
      const word = registered.current.get(id)?.element.querySelector<HTMLElement>("[data-footer-word]");
      if (!word) return [];
      const own = word.getBoundingClientRect().width;
      const button = word.closest("button");
      const least = button ? Number.parseFloat(getComputedStyle(button).minWidth) || 0 : 0;
      const first = word.dataset.footerWord === "first";
      const widths = wordWidths(width, own, word.parentElement?.style.width !== "0px", least);
      return [{ id, ...widths, rank: first ? Number.MAX_SAFE_INTEGER : rank }];
    });
    // A phone's bar is all icons, like the navigation beside it: no room for words, and none counted that still stand.
    const variants = footerWidths(thumb ? 0 : available, measured, gap, words);
    const moreWidth = registered.current.get(FOOTER_MORE)?.element.getBoundingClientRect().width ?? 32;
    const next = fitFooter(available, variants.items, gap, moreWidth);
    const measuredIds = measured.map((item) => item.id);
    const empty = variants.items.filter((item) => item.width <= 0).map((item) => item.id);
    const concealedFocus = next.hidden.find((id) =>
      registered.current.get(id)?.element.contains(document.activeElement),
    );
    if (concealedFocus && !overflowOpen) {
      lastFocused.current = concealedFocus;
      restoreFocus.current = FOOTER_MORE;
    } else if (!next.hidden.length && registered.current.get(FOOTER_MORE)?.element.contains(document.activeElement)) {
      restoreFocus.current =
        lastFocused.current && next.visible.includes(lastFocused.current)
          ? lastFocused.current
          : (next.visible[0] ?? null);
    }
    setLayout((current) =>
      current.width === available &&
      current.measured.join("\0") === measuredIds.join("\0") &&
      current.worded.join("\0") === variants.worded.join("\0") &&
      current.hidden.join("\0") === next.hidden.join("\0") &&
      current.empty.join("\0") === empty.join("\0")
        ? current
        : {
            measured: measuredIds,
            hidden: next.hidden,
            empty,
            worded: variants.worded,
            width: available,
          },
    );
  };
  useLayoutEffect(() => {
    const element = root.current;
    if (!element) return;
    observer.current = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(queue);
    changes.current = new MutationObserver(queue);
    changes.current.observe(element, { subtree: true, childList: true });
    observer.current?.observe(element);
    for (const item of registered.current.values()) {
      for (const target of targets(item.element)) observer.current?.observe(target);
      changes.current.observe(item.element, {
        subtree: true,
        childList: true,
        attributes: true,
        attributeFilter: MEASURED_ATTRIBUTES,
      });
    }
    const relocated = () => measurement.current();
    window.addEventListener(FOOTER_RELOCATED, relocated);
    window.addEventListener("resize", queue);
    document.fonts?.addEventListener("loadingdone", queue);
    queue();
    return () => {
      observer.current?.disconnect();
      observer.current = null;
      changes.current?.disconnect();
      changes.current = null;
      window.removeEventListener(FOOTER_RELOCATED, relocated);
      window.removeEventListener("resize", queue);
      document.fonts?.removeEventListener("loadingdone", queue);
      if (pending.current !== null) cancelAnimationFrame(pending.current);
      pending.current = null;
    };
  }, [queue]);
  useLayoutEffect(() => {
    const focused = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    if (overflowTarget && overflowOpen) {
      layout.hidden.forEach((id, index) => {
        const host = registered.current.get(id)?.host;
        if (host && host.parentElement === overflowTarget && overflowTarget.children[index] !== host)
          overflowTarget.insertBefore(host, overflowTarget.children[index] ?? null);
      });
      if (focused && overflowTarget.contains(focused) && document.activeElement !== focused)
        focused.focus({ preventScroll: true });
    }
    const target = restoreFocus.current;
    if (target && (target === FOOTER_MORE ? layout.hidden.length > 0 : !layout.hidden.includes(target))) {
      registered.current.get(target)?.element.querySelector<HTMLElement>("button,a,input")?.focus();
      restoreFocus.current = null;
    }
  }, [layout.hidden, overflowTarget, overflowOpen]);
  return (
    <FooterContext
      value={{ ...layout, thumb, register, overflowOpen, setOverflowOpen, overflowTarget, setOverflowTarget }}
    >
      <footer
        {...props}
        data-footer-width={layout.width}
        ref={root}
        className={cn("relative flex min-w-0 items-center", className)}
      >
        {children}
      </footer>
    </FooterContext>
  );
}

export function FooterPart({
  id,
  priority = 0,
  pinned = false,
  label,
  children,
  className,
}: {
  id: string;
  priority?: number;
  pinned?: boolean;
  label?: string;
  children: ReactNode;
  className?: string;
}) {
  const anchor = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const [host] = useState(() => document.createElement("div"));
  const { register, thumb, measured, hidden, empty, overflowOpen, overflowTarget } = useFooterLayout();
  // A late contribution must not expose a temporary pointer target before its capacity decision commits.
  const measuring = id !== FOOTER_MORE && !measured.includes(id);
  const concealed = id === FOOTER_MORE ? hidden.length === 0 : measuring || hidden.includes(id) || empty.includes(id);
  const inOverflow = hidden.includes(id) && overflowOpen && !!overflowTarget;
  useLayoutEffect(() => {
    if (!content.current) return;
    host.dataset.footerHost = id;
    return register(id, { element: content.current, host, priority, pinned });
  }, [id, priority, pinned, register, host]);
  useLayoutEffect(() => {
    const parent = inOverflow ? overflowTarget : anchor.current;
    if (!parent || host.parentElement === parent) return;
    const focused = host.contains(document.activeElement) ? (document.activeElement as HTMLElement) : null;
    parent.appendChild(host);
    host.className = inOverflow ? "w-full" : "inline-flex";
    if (focused && (!concealed || inOverflow)) focused.focus({ preventScroll: true });
    // While the page changes between its phone and desktop layout the footer is not shown and refuses focus. Try once
    // more when it is, unless something else has it by then; closing More reruns this effect, so nothing cancels it.
    if (focused && document.activeElement === document.body)
      requestAnimationFrame(() => {
        if (host.contains(focused) && document.activeElement === document.body) focused.focus({ preventScroll: true });
      });
    // Clamped panes recalculate when their anchor relocates without changing size.
    const frame = requestAnimationFrame(() => window.dispatchEvent(new Event(FOOTER_RELOCATED)));
    return () => cancelAnimationFrame(frame);
  }, [host, inOverflow, overflowTarget, concealed]);
  useLayoutEffect(() => () => host.remove(), [host]);
  const description = label ?? nameOf(content.current?.querySelector("button")) ?? id;
  // Under More an item is one row, its name beside its icon, unless it shows that name itself.
  const named = inOverflow && !shows(content.current, description);
  return (
    <>
      <div
        ref={anchor}
        data-footer-part={id}
        data-footer-hidden={
          measuring ? "measuring" : hidden.includes(id) ? "overflow" : empty.includes(id) ? "empty" : undefined
        }
        aria-hidden={concealed || undefined}
        inert={concealed}
        className={cn(
          "inline-flex w-max shrink-0 items-center",
          concealed && "invisible pointer-events-none absolute top-0 left-0",
          className,
        )}
      />
      {createPortal(
        // biome-ignore lint/a11y/noStaticElementInteractions: the item's own button is the control; its row only takes the press of a finger beside it
        // biome-ignore lint/a11y/useKeyWithClickEvents: the keyboard reaches the item's own button
        <div
          className={
            inOverflow
              ? "flex min-h-8 w-full items-center gap-2 rounded px-1 hover:bg-accent/60 pointer-coarse:min-h-11"
              : "inline-flex"
          }
          onClick={inOverflow ? (event) => pressBeside(event, content.current) : undefined}
        >
          <div
            ref={content}
            data-footer-content={id}
            className={cn("inline-flex w-max shrink-0 items-center text-ui", thumb && THUMB)}
          >
            <PartId value={id}>
              <InMore value={inOverflow}>
                <FooterVisibility value={!concealed || inOverflow}>{children}</FooterVisibility>
              </InMore>
            </PartId>
          </div>
          {named && <span className="min-w-0 break-words text-ui-sm">{description}</span>}
        </div>,
        host,
      )}
    </>
  );
}

/** What a button is called, without the word beside its icon, which repeats it. */
function nameOf(button: HTMLElement | null | undefined): string | null {
  if (!button) return null;
  const words = [...button.querySelectorAll("[data-footer-word]")].map((word) => word.textContent ?? "").join("");
  return button.getAttribute("aria-label") ?? button.textContent?.slice(0, -words.length || undefined).trim() ?? null;
}

/** Whether an item says `name` for everyone to read; a text only for screen readers does not count. */
function shows(item: HTMLElement | null, name: string): boolean {
  return [...(item?.querySelectorAll<HTMLElement>("*") ?? [])].some(
    (part) =>
      !part.closest(".sr-only") &&
      [...part.childNodes].some((node) => node.nodeType === Node.TEXT_NODE && node.textContent?.trim() === name),
  );
}

/** A press in the row beside an item is one on the item's button when it has just one; with several (a player's) the
 *  row cannot say which. An open pane is drawn elsewhere, so what is pressed in there is none of the row's. */
function pressBeside({ target, currentTarget }: ReactMouseEvent<HTMLElement>, item: HTMLElement | null) {
  if (!(target instanceof Node) || !currentTarget.contains(target) || item?.contains(target)) return;
  const [button, another] = item?.querySelectorAll<HTMLElement>("button, a[href]") ?? [];
  if (!another) button?.click();
}

/**
 * The name beside an icon, last in its button: it is there while the bar has room, and gone before any item has to leave
 * it. `first`: the button does something and has no pane that says what, so it has its word before the others, and
 * keeps it under More.
 */
export function FooterWord({ children, first = false }: { children: string; first?: boolean }) {
  const inMore = useContext(InMore);
  const id = useContext(PartId);
  const layout = useContext(FooterContext);
  // Outside a footer nothing measures the room; under More a row has its name beside it already.
  if (!layout || (inMore && !first)) return null;
  const wordless = !layout.worded.includes(id) && !inMore;
  return (
    <span aria-hidden className="overflow-hidden" style={wordless ? { width: 0 } : undefined}>
      {/* Not painted, but read: what stands before it is another word ("3 Heinzels"), as its spoken name has it. */}{" "}
      <span
        data-footer-word={first ? "first" : ""}
        className="inline-block whitespace-pre pl-1.5 text-ui-sm font-normal"
      >
        {children}
      </span>
    </span>
  );
}

function containsControlled(root: HTMLElement | null, target: EventTarget | null): boolean {
  if (!(target instanceof Node) || !root) return false;
  const pending = [root],
    seen = new Set<HTMLElement>();
  while (pending.length) {
    const item = pending.pop();
    if (!item || seen.has(item)) continue;
    if (item.contains(target)) return true;
    seen.add(item);
    for (const control of item.querySelectorAll("[aria-controls]"))
      for (const id of (control.getAttribute("aria-controls") ?? "").split(/\s+/)) {
        const pane = document.getElementById(id);
        if (pane) pending.push(pane);
      }
  }
  return false;
}

/** Only genuinely hidden controls move here; their original mounted instances remain authoritative. */
export function FooterMore() {
  const { hidden, overflowOpen: open, setOverflowOpen, setOverflowTarget } = useFooterLayout();
  const trigger = useRef<HTMLButtonElement>(null);
  const pane = useRef<HTMLDivElement>(null);
  const reposition = useRef<(() => void) | null>(null);
  const [at, setAt] = useState({ left: 0, top: 0, maxHeight: 400 });
  const id = useId();
  const panelRef = useCallback(
    (element: HTMLDivElement | null) => {
      pane.current = element;
      setOverflowTarget(element);
    },
    [setOverflowTarget],
  );
  useLayoutEffect(() => {
    // Let each item move its focused control back to the footer before unmounting the list.
    if (!hidden.length && open) setOverflowOpen(false);
  }, [hidden.length, open, setOverflowOpen]);
  useLayoutEffect(() => {
    if (!open || !pane.current || !trigger.current) return;
    const panel = pane.current;
    const position = () => {
      if (!trigger.current) return;
      const anchor = trigger.current.getBoundingClientRect();
      const viewport = viewportBounds();
      // Translate the pane upwards from a viewport-bounded bottom edge. Newly relocated or growing rows then
      // extend upwards immediately, without waiting for ResizeObserver to replace an obsolete measured top.
      const bottomEdge = Math.max(viewport.top + 8, Math.min(anchor.top - 6, viewport.top + viewport.height - 8));
      const next = {
        left: placePopover(anchor, { width: panel.getBoundingClientRect().width, height: 0 }, "above").left,
        top: bottomEdge,
        maxHeight: Math.max(1, Math.min(viewport.height - 16, bottomEdge - viewport.top - 8)),
      };
      setAt((old) => (old.left === next.left && old.top === next.top && old.maxHeight === next.maxHeight ? old : next));
    };
    reposition.current = position;
    position();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(position);
    observer?.observe(panel);
    const unwatchViewport = watchViewport(position);
    window.addEventListener(FOOTER_RELOCATED, position);
    window.addEventListener("scroll", position, true);
    const outside = (event: MouseEvent) => {
      if (!trigger.current?.contains(event.target as Node) && !containsControlled(panel, event.target))
        setOverflowOpen(false);
    };
    window.addEventListener("mousedown", outside);
    return () => {
      reposition.current = null;
      observer?.disconnect();
      unwatchViewport();
      window.removeEventListener(FOOTER_RELOCATED, position);
      window.removeEventListener("scroll", position, true);
      window.removeEventListener("mousedown", outside);
    };
  }, [open, setOverflowOpen]);
  useLayoutEffect(() => {
    if (open) reposition.current?.();
  });
  // Into the list, not its first item: focusing a status previews its detail, which can cover the other rows.
  usePaneFocus({ open, pane, opener: trigger, onClose: () => setOverflowOpen(false) });
  return (
    <FooterPart id={FOOTER_MORE}>
      <button
        ref={trigger}
        type="button"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        aria-label={t("status.more")}
        title={t("status.more")}
        onClick={() => setOverflowOpen(!open)}
        className="flex size-8 items-center justify-center rounded hover:bg-accent/60 hover:text-foreground"
      >
        <Ellipsis aria-hidden className="size-4" />
      </button>
      {open &&
        createPortal(
          <section
            id={id}
            ref={panelRef}
            aria-label={t("status.more")}
            tabIndex={-1}
            className="viewport-popover fixed z-(--layer-popover) flex w-72 -translate-y-full max-w-[calc(var(--hz-viewport-width,100vw)-2rem)] flex-col overflow-y-auto rounded-xl border border-border bg-popover p-2 text-sm text-foreground shadow-xl"
            style={at}
          />,
          document.body,
        )}
    </FooterPart>
  );
}
