// Actions (design/README.md, "Actions"): chrome as at most three ghost icons at the right of the title row, content
// actions in one bottom row under a divider. In a footer pane and on a card with a whole text every action shows its
// words while they fit; elsewhere, and where there is no room, the first action leads with icon and words and every
// other one is icon-only (its words are its name and tooltip). Destructive last.
import { ArrowRight, ArrowUpRight, ChevronRight, ExternalLink, type LucideIcon } from "lucide-react";
import {
  Children,
  type ComponentProps,
  cloneElement,
  createContext,
  type FocusEvent,
  Fragment,
  isValidElement,
  type ReactNode,
  useContext,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { refreshIcon, refreshName } from "@/lib/refreshFeedback";
import { cn } from "@/lib/utils";

/** A footer pane's way to close itself: an action that takes the person elsewhere calls it, so the pane never covers
 *  what it opened. Outside a pane there is nothing to close. */
export const PaneLeave = createContext<(() => void) | null>(null);

type Words = "lead" | "all" | "none";
/** How the words fit their row: every action's (a text card's answers), the lead's beside the icons, or none. */
type Fit = "all" | "line" | "icon";
const MODE: Record<Fit, Words> = { all: "all", line: "lead", icon: "none" };
/** The next fit with fewer words, and with more. */
const LESS = { all: "line", line: "icon" } as const;
const MORE = { line: "all", icon: "line" } as const;
/** What the row tells each action: whether it shows its words. Outside a row (chrome) every action is an icon. */
const Slot = createContext<{ index: number; words: Words; dialog?: boolean; frame?: boolean }>({
  index: 1,
  words: "lead",
});
/** Signs that only say "there is more somewhere": in a footer pane they never stand without their words. */
const ARROWS: ReadonlySet<unknown> = new Set([ArrowRight, ArrowUpRight, ChevronRight, ExternalLink]);

/**
 * The only action row: a divider, then the actions.
 * `words="lead"` (default): the first action shows its words, the rest are icons on one line. When the row is too
 * narrow for all of them, the lead shrinks to its icon with its words as tooltip and name (`data-words="none"`): the
 * row never takes a second line (owner rule, 43q). Measured before paint and again on every resize: a row that grows
 * gets the lead's words back.
 * `words="fit"`: a footer pane, and a card with a whole text, whose actions must be told apart without a tooltip:
 * every action shows its words while they fit on the line, and only then the row steps back to the lead's.
 * `words="all"` with `align="end"`: a dialog's answers, Cancel first and the committing action last.
 */
export function PaneActions({
  children,
  className,
  align = "start",
  words = "lead",
  frame = false,
  note,
}: {
  children?: ReactNode;
  className?: string;
  align?: "start" | "end";
  words?: "lead" | "all" | "fit";
  /** The row a footer pane's frame draws (FooterItem); a row drawn inside a pane's content is not. */
  frame?: boolean;
  /** One sentence about what the actions do, between the divider and the row. */
  note?: ReactNode;
}) {
  // Only PaneAction may sit in the row, so a text link or a differently sized button cannot creep in beside them:
  // development and tests fail loudly, a release drops the stranger rather than the whole pane.
  const all = flatten(children);
  // A marker rather than identity, so a hot-reloaded PaneAction still counts; keys are made unique across fragments.
  const items = all.filter(
    (item) => isValidElement(item) && (item.type as { paneAction?: boolean }).paneAction === true,
  );
  if (import.meta.env.DEV && items.length !== all.length)
    throw new Error("PaneActions holds only PaneAction children (design/README.md)");
  const row = useRef<HTMLFieldSetElement>(null);
  const widest = words === "fit" ? "all" : "line";
  const [fit, setFit] = useState<Fit>(widest);
  // The row width each fit's words need, learnt when the row overflowed with them.
  const needs = useRef({ all: 0, line: 0 });
  // The row's shape: every action's key and the lead's words. Any change makes the learnt widths stale.
  const shape = items
    .map((item, index) => (isValidElement<{ children?: unknown }>(item) ? `${item.key}` : `${index}`))
    .concat(
      items
        .slice(0, words === "fit" ? undefined : 1)
        .map((item) => (isValidElement<{ children?: unknown }>(item) ? String(item.props.children) : "")),
    )
    .join("\n");
  const measured = useRef(shape);
  useLayoutEffect(() => {
    const element = row.current;
    if (words === "all" || !element) return;
    if (measured.current !== shape) {
      // A new shape forgets what it learnt and measures from one line; drawn in another fit, it first returns to
      // all its words, and the next layout effect measures that.
      measured.current = shape;
      needs.current = { all: 0, line: 0 };
      if (fit !== widest) {
        setFit(widest);
        return;
      }
    }
    const measure = () => setFit(nextFit(element, fit, widest, needs.current));
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(element);
    return () => observer?.disconnect();
  });
  // A row whose every action is conditionally hidden draws no stray divider.
  if (!items.length) return null;
  const mode: Words = words === "all" ? "all" : MODE[fit];
  // A fieldset is a named group: assistive technology announces the row as the pane's actions.
  const drawn = (
    <fieldset
      ref={row}
      data-pane-actions=""
      data-pane-frame={frame ? "" : undefined}
      data-words={mode}
      aria-label={t("pane.actions")}
      onFocus={frame ? revealFocusedAction : undefined}
      className={cn(
        "mt-2 flex min-w-0 items-center gap-1.5 border-t border-border px-1.5 pt-2 pb-1",
        "flex-nowrap",
        // Keep the row in view and contain any overflow from arrows that still need their words in the narrowest fit.
        frame && "sticky bottom-0 z-10 overflow-x-auto bg-popover",
        align === "end" && (frame ? "justify-end-safe" : "justify-end"),
        className,
        note && "mt-0 border-t-0",
      )}
    >
      {items.map((item, index) => (
        <Slot.Provider
          key={isValidElement(item) ? item.key : index}
          value={{ index, words: mode, dialog: words === "all", frame }}
        >
          {item}
        </Slot.Provider>
      ))}
    </fieldset>
  );
  if (!note) return drawn;
  return (
    <div className="shrink-0 border-t border-border">
      <p className="px-4 pt-3 text-sm text-muted-foreground">{note}</p>
      {drawn}
    </div>
  );
}

/** Focus inside a fixed pane can leave the action outside its scrollable row. Move only that row. */
function revealFocusedAction({ currentTarget: row, target: action }: FocusEvent<HTMLFieldSetElement>) {
  if (row === action || !action.matches(":focus-visible") || row.scrollWidth <= row.clientWidth) return;
  const view = row.getBoundingClientRect();
  const button = action.getBoundingClientRect();
  const left = button.left - view.left;
  const right = button.right - view.right;
  if (left < 0) row.scrollBy({ left: left - 4 });
  else if (right > 0) row.scrollBy({ left: right + 4 });
}

/**
 * The fit a row's current layout calls for. A row that overflows with its words draws fewer of them and records the
 * width they needed; a row at least that wide gets them back.
 */
function nextFit(element: HTMLElement, fit: Fit, widest: "all" | "line", needs: Record<"all" | "line", number>): Fit {
  const width = element.clientWidth;
  if (fit !== widest && fit !== "all") {
    const more = MORE[fit];
    if (needs[more] && width >= needs[more]) return more;
  }
  if (fit === "icon" || element.scrollWidth <= width + 1) return fit;
  needs[fit] = element.scrollWidth;
  return LESS[fit];
}

/** The row's actions with fragments unwrapped and empty conditionals dropped; keys carry their fragment's key. */
function flatten(children: ReactNode, prefix = ""): ReactNode[] {
  return Children.toArray(children).flatMap((child) => {
    if (!isValidElement<{ children?: ReactNode }>(child)) return [child];
    if (child.type === Fragment) return flatten(child.props.children, `${prefix}${child.key}/`);
    return [prefix ? cloneElement(child, { key: `${prefix}${child.key}` }) : child];
  });
}

type Target = { onClick?: () => void; to?: string; href?: string };

/**
 * One action. `icon` is required and `children` are its words: shown beside the icon when the row says so (the
 * lead, or every action of a dialog's row), otherwise the accessible name and the tooltip. Outlined; `primary` is
 * a dialog row's committing action in solid ink (outlined anywhere else), `destructive` is red (and last, behind a confirming dialog), `ghost` is chrome
 * or a list row's action. `to` navigates inside the app, `href` opens outside it in a new tab.
 */
export function PaneAction({
  icon: Icon,
  children,
  primary = false,
  destructive = false,
  ghost = false,
  leaves = false,
  spinning = false,
  refreshFailed = false,
  to,
  href,
  className,
  ...props
}: Omit<ComponentProps<"button">, "children"> &
  Target & {
    icon: LucideIcon;
    children: string;
    primary?: boolean;
    destructive?: boolean;
    ghost?: boolean;
    leaves?: boolean;
    /** The icon turns while the action works (a check running), and stops when it ends. */
    spinning?: boolean;
    /** The last refresh failed; clear its error while the next read is in flight. */
    refreshFailed?: boolean;
  }) {
  const slot = useContext(Slot);
  const leave = useContext(PaneLeave);
  // Going somewhere in the app (`to=`, or `leaves`) closes the pane the action sits in.
  if (leave && (to || leaves)) {
    const own = props as { onClick?: (event: unknown) => void };
    const click = own.onClick;
    own.onClick = (event) => {
      click?.(event);
      leave();
    };
  }
  // Solid ink only for a dialog row's committing action; elsewhere a lead stands out by its words, outlined (ceoe).
  const commits = primary && slot.dialog === true;
  if (primary && !commits && import.meta.env.DEV)
    console.warn(
      'PaneAction primary is the committing action of a dialog row (PaneActions words="all"); drawn outlined',
    );
  // `whitespace-nowrap` keeps the words on one line, so a row too narrow overflows measurably and steps to fewer
  // words instead of breaking them onto a second line.
  const arrow = slot.frame === true && ARROWS.has(Icon);
  const words = slot.words === "all" || (slot.words === "lead" && slot.index === 0) || arrow;
  const look = {
    size: "sm" as const,
    variant: commits ? ("solid" as const) : ghost ? ("ghost" as const) : ("outline" as const),
    className: cn(
      "shrink-0 pointer-coarse:h-11",
      !words && "w-8 px-0 pointer-coarse:w-11",
      words && !slot.dialog && "whitespace-nowrap",
      // Red: the outlined icon in place, or the filled committing button of a dialog that destroys something.
      destructive && (commits ? "bg-bad text-background" : "text-bad"),
      className,
    ),
    "data-pane-action": words ? "text" : "icon",
    "data-keeps-words": arrow ? "" : undefined,
    ...(!words || refreshFailed
      ? { "aria-label": refreshName(children, spinning, refreshFailed), title: children }
      : {}),
  };
  const body = (
    <>
      <Icon aria-hidden className={refreshIcon(spinning, refreshFailed)} data-spinning={spinning ? "" : undefined} />
      {words && children}
    </>
  );
  if (to)
    return (
      <Button {...look} asChild>
        <Link to={to} {...(props as Omit<ComponentProps<"a">, "href">)}>
          {body}
        </Link>
      </Button>
    );
  if (href)
    return (
      <Button {...look} asChild>
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          onClick={props.onClick as ComponentProps<"a">["onClick"]}
        >
          {body}
        </a>
      </Button>
    );
  return (
    <Button type="button" {...look} aria-busy={spinning || undefined} {...props}>
      {body}
    </Button>
  );
}

PaneAction.paneAction = true;

/**
 * A container's title row: its words, then `chrome`, at most three ghost icon `PaneAction`s acting on the container
 * itself (Close, Dismiss, Collapse). A footer pane closes on its own; only for a finger on a small screen
 * does it carry a Close here.
 */
export function PaneTitle({
  children,
  chrome,
  as: Heading = "p",
  sticky = false,
}: {
  children: ReactNode;
  chrome?: ReactNode;
  /** Stays in view while its pane scrolls, as the action row does: its Close must stay in reach. */
  sticky?: boolean;
  /** The element for the words: a panel's title is a heading. */
  as?: "p" | "h2" | "h3";
}) {
  return (
    <div
      className={cn(
        "flex min-h-8 min-w-0 flex-1 items-center justify-between gap-2 px-1.5",
        sticky && "sticky top-0 z-10 bg-popover",
      )}
    >
      <Heading className="min-w-0 font-medium">{children}</Heading>
      {chrome && (
        <div data-pane-chrome="" className="flex shrink-0 items-center gap-1.5">
          {chrome}
        </div>
      )}
    </div>
  );
}

/**
 * Chrome for a container without a title row of its own (a card whose heading is part of its body): the same ghost
 * icons, pinned to the top right corner. The body leaves `pr-10` (one icon) or `pr-20` (two) free.
 */
export function PaneChrome({ children }: { children: ReactNode }) {
  return (
    <div data-pane-chrome="" className="absolute top-1.5 right-1.5 flex items-center gap-1.5">
      {children}
    </div>
  );
}

/** Buttons and links a container may show only in its action row, chrome or a list row's own `data-row-actions`; switches, the radios of a segmented choice and form fields are content. */
const ACTION =
  'button:not([role="switch"]):not([role="radio"]):not([data-nav-row]), a[href]:not([data-prose-link]):not([data-nav-row]), [role="button"], [role="link"]:not([data-prose-link]):not([data-nav-row]), [role="menuitem"]';

/**
 * What breaks the action structure (design/README.md, "Actions") of a pane, card or dialog: an action outside the
 * row or chrome, content after the row, a second row, an action that is not a PaneAction, one without an icon or a
 * name, words on more than the lead (unless the row is a dialog's), and actions on more than one line.
 */
export function actionStructureProblems(container: Element): string[] {
  const rows = container.querySelectorAll("[data-pane-actions]");
  const problems: string[] = [];
  if (rows.length > 1) problems.push(`${rows.length} action rows; a pane has one`);
  const row = rows[0];
  const chromes = [...container.querySelectorAll("[data-pane-chrome]")];
  for (const element of container.querySelectorAll(ACTION))
    if (
      !row?.contains(element) &&
      !chromes.some((chrome) => chrome.contains(element)) &&
      !element.closest("[data-row-actions]") &&
      !element.closest("[data-view-controls]")
    )
      problems.push(`"${element.getAttribute("aria-label") ?? element.textContent?.trim()}" is outside the action row`);
  const all = container.querySelectorAll("*");
  const last = all[all.length - 1];
  if (row && last && !row.contains(last)) problems.push("content follows the action row");
  if (!row) return problems;
  const actions = [...row.querySelectorAll(ACTION)];
  const name = (element: Element) => element.getAttribute("aria-label") ?? element.textContent?.trim();
  const mode = row.getAttribute("data-words");
  for (const [index, action] of actions.entries()) {
    if (!action.hasAttribute("data-pane-action")) {
      problems.push(`"${name(action)}" is not a PaneAction`);
      continue;
    }
    if (!action.querySelector("svg")) problems.push(`"${name(action)}" has no icon`);
    const words = action.getAttribute("data-pane-action") === "text";
    if (!words && !(action.getAttribute("aria-label") && action.getAttribute("title")))
      problems.push(`"${name(action)}" is icon-only without a name and tooltip`);
    const expected = mode === "all" || (mode === "lead" && index === 0) || action.hasAttribute("data-keeps-words");
    if (words !== expected)
      problems.push(`"${name(action)}" ${words ? "shows words; only the lead does" : "is the lead without its words"}`);
  }
  // One line, measurable wherever layout runs.
  const top = (action: Element) => Math.round(action.getBoundingClientRect().top);
  const tops = new Set(actions.map(top));
  if (tops.size > 1) problems.push(`the actions wrap onto ${tops.size} lines`);
  return problems;
}

/** Throws, in development and tests only, when a container breaks the action structure. */
export function assertActionStructure(container: Element) {
  if (!import.meta.env.DEV) return;
  const problems = actionStructureProblems(container);
  if (problems.length) throw new Error(`Action structure (design/README.md, "Actions"): ${problems.join("; ")}`);
}
