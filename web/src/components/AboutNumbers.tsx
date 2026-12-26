// "About these numbers": the small (i) beside a title that says where its numbers come from (design/README.md, "About
// these numbers"). A mouse over it shows the lines, a press keeps them open and takes the focus there; on a phone they
// are a sheet from below. Escape and a press beside them close them. Whatever says nothing about its numbers has no (i).
import { Info, X } from "lucide-react";
import { type MouseEvent, type PointerEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { components } from "@/api/schema";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { PaneAction } from "@/components/PaneActions";
import { Pane } from "@/features/point/Pane";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { zoneTime } from "@/lib/zoneTime";

export type About = components["schemas"]["About"];

const LINES = [
  ["where", "contrib.about.where"],
  ["what", "contrib.about.what"],
  ["how", "contrib.about.how"],
  ["missing", "contrib.about.missing"],
] as const;
/** A mouse that only crosses the sign, on its way to the buttons beside it, opens nothing. */
export const OPEN_AFTER = 200;
/** The way from the sign to the lines crosses a small gap. */
const CLOSE_AFTER = 200;

/** "09:30" for today, else with its day before it: "Thu 5 Mar, 09:30". */
function lastRead(at: string, now = new Date()): string | null {
  const read = new Date(at);
  if (Number.isNaN(read.getTime())) return null;
  if (read.toDateString() === now.toDateString()) return zoneTime(read);
  const day = read.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" });
  return `${day.replace(",", "")}, ${zoneTime(read)}`;
}

/** Each thing it says as a label and one line, in the order a person asks. */
function said(about: About): [label: string, text: string][] {
  const read = about.read_at ? lastRead(about.read_at) : null;
  return [
    ...LINES.flatMap(([name, label]): [string, string][] => (about[name] ? [[t(label), about[name]]] : [])),
    ...(read ? [[t("contrib.about.readAt"), read] as [string, string]] : []),
  ];
}

/** The same lines as plain text, for "Ask <Name>": who answers knows them too. */
export function aboutText(about: About | null | undefined): string {
  return about
    ? said(about)
        .map(([label, text]) => `\n${label}: ${text}`)
        .join("")
    : "";
}

const isPhone = () => window.matchMedia?.("(max-width: 639px)").matches ?? false;

/** The sign and its lines. It stands right after the title it belongs to, so a screen reader meets it there. */
export function AboutNumbers({ about, className }: Readonly<{ about: About | null | undefined; className?: string }>) {
  const sign = useRef<HTMLButtonElement>(null);
  const pane = useRef<HTMLDivElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const [open, setOpen] = useState<"preview" | "pinned" | "sheet" | null>(null);
  const id = useId();
  const later = (then: () => void, wait: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(then, wait);
  };
  const close = () => {
    window.clearTimeout(timer.current);
    setOpen(null);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  useEffect(() => {
    if (open !== "pinned") return;
    const beside = (event: globalThis.PointerEvent) => {
      const target = event.target as Node;
      if (!sign.current?.contains(target) && !pane.current?.contains(target)) setOpen(null);
    };
    window.addEventListener("pointerdown", beside);
    return () => window.removeEventListener("pointerdown", beside);
  }, [open]);
  const lines = about ? said(about) : [];
  if (!lines.length) return null;
  const name = t("contrib.about.title");
  // Only a mouse hovers: a finger that lands here also "enters", and never leaves.
  const enter = (event: PointerEvent) => {
    if (event.pointerType !== "mouse" || isPhone()) return;
    if (open) window.clearTimeout(timer.current);
    else later(() => setOpen("preview"), OPEN_AFTER);
  };
  const leave = () => later(() => setOpen((was) => (was === "preview" ? null : was)), CLOSE_AFTER);
  const list = (
    <dl id={`${id}-lines`} className="flex flex-col gap-2 text-sm text-pretty wrap-anywhere">
      {lines.map(([label, text]) => (
        <div key={label}>
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd>{text}</dd>
        </div>
      ))}
    </dl>
  );
  return (
    <span data-pane-chrome="" className={cn("inline-flex shrink-0", className)}>
      <PaneAction
        ghost
        icon={Info}
        ref={sign}
        data-about-sign=""
        // Its lines are the tooltip: the browser's own would stand over them.
        title={undefined}
        aria-expanded={open !== null}
        aria-haspopup="dialog"
        aria-controls={open ? id : undefined}
        className="text-muted-foreground hover:text-foreground"
        onPointerEnter={enter}
        onPointerLeave={leave}
        onClick={() => {
          window.clearTimeout(timer.current);
          // Safari gives a pressed button no focus, and the sheet gives it back to whatever had it.
          sign.current?.focus({ preventScroll: true });
          setOpen(open === "pinned" || open === "sheet" ? null : isPhone() ? "sheet" : "pinned");
        }}
      >
        {name}
      </PaneAction>
      {open && (
        <Apart>
          {open === "sheet" ? (
            <Pane titleId={`${id}-title`} onClose={close} className="w-full">
              <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border pr-2 pl-4">
                <h2 id={`${id}-title`} className="min-w-0 truncate text-ui font-medium">
                  {name}
                </h2>
                <div data-pane-chrome="" className="ml-auto flex">
                  <PaneAction ghost icon={X} onClick={close}>
                    {t("contrib.about.close")}
                  </PaneAction>
                </div>
              </header>
              <div className="min-h-0 overflow-y-auto p-4">{list}</div>
            </Pane>
          ) : (
            createPortal(
              <AnchoredPopover
                id={id}
                anchor={sign}
                contentRef={pane}
                role="dialog"
                aria-label={name}
                aria-describedby={`${id}-lines`}
                into={open === "pinned" ? "pane" : "none"}
                onClose={close}
                // Over a footer pane that holds the sign.
                className="z-[calc(var(--layer-popover,40)+2)] w-80 px-3 py-2.5 text-foreground"
                onPointerEnter={enter}
                onPointerLeave={leave}
                onKeyDown={(event) => {
                  // Nothing in it takes the focus: Tab goes on from the sign.
                  if (event.key !== "Tab") return;
                  sign.current?.focus({ preventScroll: true });
                  close();
                }}
              >
                {list}
              </AnchoredPopover>,
              document.body,
            )
          )}
        </Apart>
      )}
    </span>
  );
}

/**
 * What happens in the lines stays there. They stand elsewhere on the page, but React still hands their events to the
 * card or pane the sign is in: an arrow key would turn its views, and a press would count as one beside a footer pane.
 */
function Apart({ children }: Readonly<{ children: ReactNode }>) {
  const stay = (event: MouseEvent) => event.stopPropagation();
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: it reacts to nothing, it only keeps events from going on
    <span
      className="contents"
      onMouseDown={stay}
      onClick={stay}
      onKeyDown={(event) => {
        if (event.key.startsWith("Arrow")) event.stopPropagation();
      }}
    >
      {children}
    </span>
  );
}

/** A card's sign: in the corner, as far left of Open and Hide as they are apart, in the room the head line leaves. */
export const CARD_SIGN = "absolute -top-1.5 right-(--about-right,0px)";
/** The room for the sign in a head line, and what it is placed by. */
export const CARD_HEAD = "relative [--about-room:calc(var(--widget-action-size,2rem)+0.25rem)]";

/** A card's heading with the sign after it; without anything to say, the heading as it is. */
export function AboutHead({
  about,
  clear = false,
  children,
}: Readonly<{
  about: About | null | undefined;
  /** What stands below is as wide as the card, a bar for one: it begins under the sign, not behind it. */
  clear?: boolean;
  children: ReactNode;
}>) {
  if (!about) return children;
  return (
    <div data-about="" className={cn(CARD_HEAD, clear && "min-h-[calc(var(--widget-action-size,2rem)-0.25rem)]")}>
      {children}
      <AboutNumbers about={about} className={CARD_SIGN} />
    </div>
  );
}

/** The heading of a section with the sign at the end of its line; without anything to say, the heading as it is. */
export function AboutLine({ about, children }: Readonly<{ about: About | null | undefined; children: ReactNode }>) {
  if (!about) return children;
  return (
    <div className="flex min-w-0 items-center justify-between gap-2">
      {children}
      {/* Taller than the line: it takes no more room than the words do. */}
      <AboutNumbers about={about} className="-my-2.5" />
    </div>
  );
}
