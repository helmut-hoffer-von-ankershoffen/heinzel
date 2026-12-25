// One item of the footer: only an icon, in the colour and shape of its state, or a short text; what it says in a pane
// above it on hover, focus or a click (which pins it), like the clock's. Every footer item is drawn with this, so
// plugin items get it for free: they declare `tone` as data and the renderer does the rest.
import { type PointerEvent, type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { type About, AboutNumbers } from "@/components/AboutNumbers";
import type { AppIcon } from "@/components/PluginIcon";
import { t } from "@/i18n";
import { focusReturns, usePaneFocus } from "@/lib/paneFocus";
import { placePopover, popoverHeight } from "@/lib/placement";
import { cn } from "@/lib/utils";
import { watchViewport } from "@/lib/viewport";
import { FOOTER_RELOCATED, useFooterVisibility, useOpenFooterOverflow } from "./FooterLayout";
import { actionStructureProblems, PaneActions, PaneLeave, PaneTitle } from "./PaneActions";

export type State = "ok" | "warn" | "bad" | "off";

/** A declared tone as a state: anything not marked good or needing attention is off (grey). */
export const stateOf = (tone: "neutral" | "ok" | "warn" | "bad" | undefined): State =>
  tone === "ok" || tone === "warn" || tone === "bad" ? tone : "off";

const COLOUR: Record<State, string> = {
  ok: "text-ok",
  warn: "text-warn",
  bad: "text-bad",
  off: "text-muted-foreground",
};
const DOT = { warn: "bg-warn", bad: "bg-bad" } as const;
const WORD: Record<State, string> = {
  ok: "state.ok",
  warn: "state.warn",
  bad: "state.bad",
  off: "state.off",
};
const CLOSE_DELAY = 200;

export function FooterItem({
  label,
  triggerLabel,
  onActivate,
  disabled = false,
  state,
  icon: Icon,
  text,
  content,
  children,
  align = "right",
  className,
  popoverClassName,
  paneName,
  hideHeading = false,
  about,
  heading = "p",
  steady = false,
  openRequest = 0,
  actions,
  actionRow,
  freeform,
  quiet = false,
}: {
  /** What it says, as its accessible name and the pane's heading. */
  label: string;
  /** A custom trigger's visible words, when they differ from the pane heading. */
  triggerLabel?: string;
  /** A deliberate one-click action; hover/focus still inspect its detail without running it. */
  onActivate?: () => void;
  disabled?: boolean;
  state: State;
  /** Its icon; without one, `text` is shown. */
  icon?: AppIcon;
  text?: string;
  /** A compact custom trigger; the button keeps its accessible label. */
  content?: ReactNode;
  /** The pane's body: detail lines, links, buttons. */
  children?: ReactNode | ((close: () => void) => ReactNode);
  align?: "left" | "right";
  /** Extra trigger styling for a specific status, such as pulsing when an update is ready. */
  className?: string;
  /** Optional pane width for content that needs more room than the standard compact footer popover. */
  popoverClassName?: string;
  /** The pane's accessible name, when it differs from `label` (a live value's time changes every second). */
  paneName?: string;
  /** No visible heading, when the trigger already shows the same words. */
  hideHeading?: boolean;
  /** Where the pane's numbers come from: a small (i) beside its heading, which then shows. */
  about?: About | null;
  /** The element of the pane's title: a pane whose title is its state names it as a heading. */
  heading?: "p" | "h2";
  /** `text` changes while shown (a clock): fixed-width digits and a width that never shrinks, so neighbours stay put. */
  steady?: boolean;
  /** Raised by the owner to pin the pane open (the desktop menu asks for the Updates pane this way). */
  openRequest?: number;
  /** Every action of the pane: `PaneAction`s in the one bottom row under a divider, after all content. */
  actions?: ReactNode;
  /** The row's layout: a pane leads with words (default); an inline confirmation answers like a dialog. */
  actionRow?: { align?: "start" | "end"; words?: "lead" | "all" };
  /**
   * Why this pane may not follow the pane structure (content, divider, one row of action buttons). Only the
   * version pane, whose release notes are prose with their own links; allowlisted in paneActionsStandards.test.ts.
   */
  freeform?: string;
  /** No pane: what it would say is already on screen (the calendar panel is open), so nothing floats over it. */
  quiet?: boolean;
}) {
  // Longest text seen, in characters: monospace `ch` units make the slot's width exact and never smaller.
  const widest = useRef(0);
  if (steady && text) widest.current = Math.max(widest.current, [...text].length);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [pinned, setPinned] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const wrapper = useRef<HTMLSpanElement>(null);
  const pane = useRef<HTMLDivElement>(null);
  const [positioned, setPositioned] = useState(false);
  const position = useRef<(() => void) | null>(null);
  const section = useRef<HTMLElement>(null);
  const visible = useFooterVisibility();
  const id = useId();
  const openOverflow = useOpenFooterOverflow();
  const pendingPin = useRef(false);
  // A request while the item is hidden in More opens that list first; the pane is pinned once it is shown there.
  const handled = useRef(0);
  useEffect(() => {
    if (openRequest <= handled.current) return;
    handled.current = openRequest;
    if (visible) setPinned(true);
    else {
      pendingPin.current = true;
      openOverflow?.(true);
    }
  }, [openRequest, visible, openOverflow]);
  useEffect(() => {
    if (visible && pendingPin.current) {
      pendingPin.current = false;
      setPinned(true);
    }
  }, [visible]);
  const open = visible && !quiet && (hovered || focused || pinned);
  // In development and tests, an open pane that breaks the structure fails loudly, on each render and late change.
  const structured = useRef(!freeform);
  structured.current = !freeform;
  useEffect(() => {
    if (!visible) {
      setHovered(false);
      setFocused(false);
      setPinned(false);
    }
  }, [visible]);
  useLayoutEffect(() => {
    if (!open) {
      setPositioned(false);
      return;
    }
    const anchor = wrapper.current,
      element = pane.current;
    if (!anchor || !element) return;
    let active = true;
    const place = () => {
      if (!active) return;
      const box = element.getBoundingClientRect(),
        trigger = anchor.getBoundingClientRect();
      const maxHeight = popoverHeight(trigger);
      const target =
        align === "left"
          ? { left: trigger.left, right: trigger.left + box.width, top: trigger.top, bottom: trigger.bottom }
          : trigger;
      const next = {
        ...placePopover(target, { width: box.width, height: Math.min(box.height, maxHeight) }, "above"),
        maxHeight,
      };
      // A descendant query can commit without rerendering this footer item. Place at its mutation
      // checkpoint, before a physical press can finish against the child's new geometry.
      for (const key of ["left", "top", "maxHeight"] as const) {
        const value = `${next[key]}px`;
        if (element.style[key] !== value) element.style[key] = value;
      }
      setPositioned(true);
    };
    position.current = place;
    place();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(place);
    observer?.observe(anchor);
    observer?.observe(element);
    const mutations = new MutationObserver((records) => {
      // Ignore placement's own writes; content changes still need synchronous measurement.
      if (records.some((record) => record.target !== element || record.attributeName !== "style")) {
        if (structured.current) assertFooterPane(element);
        place();
      }
    });
    mutations.observe(element, { subtree: true, childList: true, characterData: true, attributes: true });
    const unwatchViewport = watchViewport(place);
    window.addEventListener(FOOTER_RELOCATED, place);
    window.addEventListener("scroll", place, true);
    return () => {
      active = false;
      position.current = null;
      observer?.disconnect();
      mutations.disconnect();
      unwatchViewport();
      window.removeEventListener(FOOTER_RELOCATED, place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, align]);
  useLayoutEffect(() => {
    if (open && structured.current && pane.current) assertFooterPane(pane.current);
    if (open) position.current?.();
  });
  useEffect(() => () => window.clearTimeout(timer.current), []);
  useEffect(() => {
    if (!pinned) return;
    const outside = (event: MouseEvent) => {
      if (!wrapper.current?.contains(event.target as Node) && !pane.current?.contains(event.target as Node))
        setPinned(false);
    };
    window.addEventListener("mousedown", outside);
    return () => window.removeEventListener("mousedown", outside);
  }, [pinned]);
  const close = () => {
    window.clearTimeout(timer.current);
    setHovered(false);
    setFocused(false);
    setPinned(false);
  };
  // Hover and focus only preview it: the focus goes in with the click that pins it.
  usePaneFocus({
    open,
    shown: positioned,
    pane: section,
    opener: wrapper,
    onClose: close,
    into: pinned ? "pane" : "none",
  });
  // Only a mouse that moves here hovers. When something above closes, the browser reports the resting mouse as entering
  // what appears under it, and a touch never leaves: either way the pane would open, or stay, over the panel tabs.
  const hover = (event: PointerEvent) => {
    if (event.pointerType === "touch") return;
    window.clearTimeout(timer.current);
    setHovered(true);
  };
  const leave = () => {
    close();
    openOverflow?.(false);
  };
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: hover and focus only show what the button opens on click
    <span
      ref={wrapper}
      className="relative inline-flex shrink-0"
      data-state={state}
      onPointerMove={hover}
      onMouseLeave={() => {
        window.clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setHovered(false), CLOSE_DELAY);
      }}
      onFocus={() => {
        if (!focusReturns()) setFocused(true);
      }}
      onBlur={(event) => {
        if (
          !wrapper.current?.contains(event.relatedTarget as Node | null) &&
          !pane.current?.contains(event.relatedTarget as Node | null)
        )
          setFocused(false);
      }}
    >
      <button
        type="button"
        onClick={
          onActivate ??
          (() => {
            // The press itself can have focused the button: the second one closes the pane all the same.
            if (pinned) setFocused(false);
            setPinned(!pinned);
          })
        }
        disabled={disabled}
        aria-expanded={onActivate ? undefined : open}
        aria-label={
          Icon ? undefined : content === undefined ? label : `${triggerLabel ?? label}, ${t(WORD[state] as "state.ok")}`
        }
        aria-controls={open ? id : undefined}
        className={cn(
          "relative flex h-6 min-w-6 items-center justify-center gap-1 rounded px-1 hover:bg-accent/60 disabled:cursor-wait disabled:opacity-60",
          Icon ? COLOUR[state] : "text-ui-sm hover:text-foreground",
          steady && "font-mono tabular-nums",
          className,
        )}
      >
        {Icon ? (
          <>
            <Icon aria-hidden className="size-4" />
            {/* A coloured image can't take the state's colour, so a state that needs attention gets a dot. */}
            {Icon.ownColours && (state === "warn" || state === "bad") && (
              <span
                aria-hidden
                data-state-dot=""
                className={cn("absolute top-0 right-0 size-1.5 rounded-full", DOT[state])}
              />
            )}
            <span className="sr-only">
              {label}, {t(WORD[state] as "state.ok")}
            </span>
          </>
        ) : content === undefined ? (
          <span
            className={steady ? "inline-block text-center" : undefined}
            style={steady ? { minWidth: `${widest.current}ch` } : undefined}
          >
            {text}
          </span>
        ) : (
          content
        )}
      </button>
      {open &&
        createPortal(
          // The pane shares hover/focus with its trigger across the small gap, and stays above body-portaled media.
          // biome-ignore lint/a11y/noStaticElementInteractions: hover only previews what the trigger opens on click
          <div
            ref={pane}
            id={id}
            className={cn(
              "viewport-popover fixed overflow-y-auto rounded-xl",
              // Its section takes the focus; this box, which would cut the ring off, draws it.
              "has-[>section:focus-visible]:outline-2 has-[>section:focus-visible]:outline-offset-2 has-[>section:focus-visible]:outline-ring",
              pinned ? "z-[calc(var(--layer-popover,40)+1)]" : "z-[var(--layer-popover,40)]",
            )}
            style={{ visibility: positioned ? undefined : "hidden" }}
            onPointerMove={hover}
            onMouseLeave={() => {
              window.clearTimeout(timer.current);
              timer.current = window.setTimeout(() => setHovered(false), CLOSE_DELAY);
            }}
            onFocus={() => setFocused(true)}
          >
            <PaneLeave.Provider value={leave}>
              <section
                ref={section}
                data-footer-pane=""
                data-focus-ring="parent"
                aria-label={paneName ?? label}
                className={cn(
                  "w-72 max-w-full rounded-xl border border-border bg-popover p-2 text-sm text-foreground shadow-xl outline-none",
                  popoverClassName,
                )}
              >
                {(!hideHeading || about) && (
                  <PaneTitle as={heading} chrome={about && <AboutNumbers about={about} />}>
                    {label}
                  </PaneTitle>
                )}
                {typeof children === "function" ? children(close) : children}
                <PaneActions frame {...actionRow}>
                  {actions}
                </PaneActions>
              </section>
            </PaneLeave.Provider>
          </div>,
          document.body,
        )}
    </span>
  );
}

/** The action structure check of any container with one action row (panes, popovers, cards). */
export const paneStructureProblems = actionStructureProblems;

/** A class list with Tailwind's `underline` (not `no-underline`, not a variant such as `hover:underline`). */
const UNDERLINED = /(?:^|\s)underline(?:\s|$)/;

/**
 * A footer pane's structure (design/README.md, "Actions"): content, then the frame's divider and one row of icon+text
 * or icon-only buttons. Beyond the shared action rules, the row is the one FooterItem draws from its `actions` (a row
 * drawn inside the content sits indented and can stack under another), and no text is underlined like a link.
 */
export function footerPaneProblems(container: Element): string[] {
  const problems = actionStructureProblems(container);
  for (const row of container.querySelectorAll("[data-pane-actions]:not([data-pane-frame])"))
    problems.push(
      `an action row inside the content ("${row.textContent?.trim() || row.getAttribute("aria-label")}"); pass its actions to FooterItem`,
    );
  for (const element of container.querySelectorAll("[class]"))
    if (UNDERLINED.test(element.getAttribute("class") ?? ""))
      problems.push(`"${element.textContent?.trim()}" is underlined like a text link`);
  return problems;
}

/** Throws, in development and tests only, when an open footer pane breaks its structure. */
function assertFooterPane(container: Element) {
  if (!import.meta.env.DEV) return;
  const problems = footerPaneProblems(container);
  if (problems.length) throw new Error(`Action structure (design/README.md, "Actions"): ${problems.join("; ")}`);
}
