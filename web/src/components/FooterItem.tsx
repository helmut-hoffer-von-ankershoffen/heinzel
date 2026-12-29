// One item of the footer: only an icon, in the colour and shape of its state, or a short text; what it is called and
// says in a pane above it on hover, focus or a click (which pins it), like the clock's. Every footer item is drawn with
// this, so plugin items get it for free: they declare `tone` as data and the renderer does the rest.
import { X } from "lucide-react";
import { type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { type About, AboutNumbers } from "@/components/AboutNumbers";
import type { AppIcon } from "@/components/PluginIcon";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { placePopover, popoverHeight } from "@/lib/placement";
import { useFingerPane, usePreviewPane } from "@/lib/previewPane";
import { cn } from "@/lib/utils";
import { watchViewport } from "@/lib/viewport";
import { FOOTER_RELOCATED, useFooterVisibility, useOpenFooterOverflow } from "./FooterLayout";
import { actionStructureProblems, PaneAction, PaneActions, PaneLeave, PaneTitle } from "./PaneActions";

/** How long an open pane still holds its place after a release: a finger's click follows it a moment later. */
const CLICK_MS = 300;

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
  /** The row's layout: every action shows its words while they fit (default); an inline confirmation answers like a dialog. */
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
  const wrapper = useRef<HTMLSpanElement>(null);
  const pane = useRef<HTMLDivElement>(null);
  const [positioned, setPositioned] = useState(false);
  const position = useRef<(() => void) | null>(null);
  const section = useRef<HTMLElement>(null);
  const visible = useFooterVisibility();
  const preview = usePreviewPane({ shown: visible, parts: [wrapper, pane] });
  const { pinned, close } = preview;
  const finger = useFingerPane();
  const pin = useRef(preview.pin);
  pin.current = preview.pin;
  const id = useId();
  const openOverflow = useOpenFooterOverflow();
  const pendingPin = useRef(false);
  // A request while the item is hidden in More opens that list first; the pane is pinned once it is shown there.
  const handled = useRef(0);
  useEffect(() => {
    if (openRequest <= handled.current) return;
    handled.current = openRequest;
    if (visible) pin.current();
    else {
      pendingPin.current = true;
      openOverflow?.(true);
    }
  }, [openRequest, visible, openOverflow]);
  useEffect(() => {
    if (visible && pendingPin.current) {
      pendingPin.current = false;
      pin.current();
    }
  }, [visible]);
  const open = preview.open && !quiet;
  // In development and tests, an open pane that breaks the structure fails loudly, on each render and late change.
  const structured = useRef(!freeform);
  structured.current = !freeform;
  useLayoutEffect(() => {
    if (!open) {
      setPositioned(false);
      return;
    }
    const anchor = wrapper.current,
      element = pane.current;
    if (!anchor || !element) return;
    let active = true;
    // An answer that arrives late makes the footer lay itself out anew, and this item's icon may move. The pane goes
    // with it, but never while something in it is pressed: the release would land beside what was pressed.
    let pressed = false;
    let released: number | undefined;
    let trigger = anchor.getBoundingClientRect();
    const place = () => {
      if (!active) return;
      const box = element.getBoundingClientRect();
      if (!pressed) trigger = anchor.getBoundingClientRect();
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
    const press = (event: PointerEvent) => {
      if (event.button !== 0 || !event.isPrimary) return;
      window.clearTimeout(released);
      pressed = true;
    };
    const release = () => {
      if (!pressed) return;
      window.clearTimeout(released);
      released = window.setTimeout(() => {
        pressed = false;
        place();
      }, CLICK_MS);
    };
    element.addEventListener("pointerdown", press, true);
    window.addEventListener("pointerup", release, true);
    window.addEventListener("pointercancel", release, true);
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
      window.clearTimeout(released);
      element.removeEventListener("pointerdown", press, true);
      window.removeEventListener("pointerup", release, true);
      window.removeEventListener("pointercancel", release, true);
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
  // Hover and focus only preview it: the focus goes in with the click that pins it.
  usePaneFocus({
    open,
    shown: positioned,
    pane: section,
    opener: wrapper,
    onClose: close,
    into: pinned ? "pane" : "none",
  });
  const leave = () => {
    close();
    openOverflow?.(false);
  };
  return (
    // Hover and focus only show what the button opens on click
    <span ref={wrapper} className="relative inline-flex shrink-0" data-state={state} {...preview.area}>
      <button
        type="button"
        onClick={onActivate ?? preview.press}
        {...preview.line}
        disabled={disabled}
        aria-expanded={onActivate ? undefined : open}
        aria-label={
          Icon ? undefined : content === undefined ? label : `${triggerLabel ?? label}, ${t(WORD[state] as "state.ok")}`
        }
        aria-controls={open ? id : undefined}
        // Without its pane nothing else would name it.
        title={quiet ? label : undefined}
        className={cn(
          "relative flex h-8 min-w-8 items-center justify-center rounded px-1 hover:bg-accent/60 disabled:cursor-wait disabled:opacity-60",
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
          // biome-ignore lint/a11y/noStaticElementInteractions: focus in the pane keeps it open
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
            data-pane-kept={pinned ? "" : undefined}
            // The pointer's events reach the span around the button too: for React the pane is inside it.
            onFocus={preview.focusInside}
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
                {(!hideHeading || about || finger) && (
                  <PaneTitle
                    as={heading}
                    sticky={finger}
                    chrome={
                      (about || finger) && (
                        <>
                          {about && <AboutNumbers about={about} />}
                          {finger && (
                            <PaneAction ghost icon={X} onClick={close}>
                              {t("pane.close")}
                            </PaneAction>
                          )}
                        </>
                      )
                    }
                  >
                    {label}
                  </PaneTitle>
                )}
                {typeof children === "function" ? children(close) : children}
                <PaneActions frame words="fit" {...actionRow}>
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
