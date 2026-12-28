// The four tabs of "Inside NAME": Now, Done, Crew, Customize. Only the open one is there and reads something, and, out of
// sight, one in which something is half written: it stays as it is while somebody looks at another one. "Customize"
// stays once it was open. Of a retired Heinzel only what it did is shown.
import { type KeyboardEvent, lazy, type ReactNode, Suspense, useId, useLayoutEffect, useRef, useState } from "react";
import type { SchemaSessionSnapshot, SchemaSessionSummary } from "@/api/schema";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { scrollerOf } from "./holdPlace";
import type { Known } from "./known";
import { type InsideTab, type PartProps, TABS } from "./parts";
import { TabOf, useTabHeld } from "./unsaved";

const Now = lazy(() => import("./now/Now"));
const Done = lazy(() => import("./done/Done"));
const Crew = lazy(() => import("./crew/Crew"));
const Customize = lazy(() => import("./customize/Customize"));

function Tabs({
  open,
  onOpen,
  panel,
  label,
}: Readonly<{
  open: InsideTab;
  onOpen: (tab: InsideTab) => void;
  /** The id of what they open. */
  panel: string;
  label: string;
}>) {
  const row = useRef<HTMLDivElement>(null);
  const move = (event: KeyboardEvent) => {
    const at = TABS.indexOf(open);
    const next = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: TABS.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    const to = (next + TABS.length) % TABS.length;
    row.current?.querySelectorAll<HTMLElement>('[role="tab"]')[to]?.focus();
    const tab = TABS[to];
    if (tab && tab !== open) onOpen(tab);
  };
  // As wide as their words; with large text the row scrolls, and the open one is in it.
  // biome-ignore lint/correctness/useExhaustiveDependencies: each time another one is open
  useLayoutEffect(() => {
    const box = row.current;
    const tab = box?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (!box || !tab) return;
    const [end, start] = [tab.offsetLeft + tab.offsetWidth, tab.offsetLeft];
    if (end > box.scrollLeft + box.clientWidth) box.scrollLeft = end - box.clientWidth;
    else if (start < box.scrollLeft) box.scrollLeft = start;
  }, [open]);
  return (
    <div
      ref={row}
      role="tablist"
      aria-label={label}
      className="relative flex shrink-0 gap-1 overflow-x-auto overscroll-x-contain border-b border-border px-2 [scrollbar-width:none]"
    >
      {TABS.map((tab) => (
        <Button
          key={tab}
          variant="ghost"
          type="button"
          role="tab"
          id={`${panel}-${tab}`}
          aria-selected={tab === open}
          aria-controls={panel}
          tabIndex={tab === open ? 0 : -1}
          onKeyDown={move}
          onClick={() => tab !== open && onOpen(tab)}
          className={cn(
            "h-auto min-h-11 min-w-14 shrink-0 rounded-none border-b-2 px-3 hover:bg-transparent focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring",
            tab === open
              ? "border-primary text-foreground"
              : "border-transparent font-normal text-muted-foreground hover:text-foreground",
          )}
        >
          {t(`inside.tab.${tab}`)}
        </Button>
      ))}
    </div>
  );
}

export type TabProps = PartProps & {
  snapshot: SchemaSessionSnapshot;
  summary: SchemaSessionSummary | undefined;
  known: Known | null;
  /** The chat is on the screen, so its messages can be shown there. */
  chatSeen: boolean;
  /** What is to be open in "Customize". */
  row: string | null;
  openRow: (what: string) => void;
};

const loading = (
  <p role="status" className="px-4 py-4 text-sm text-muted-foreground">
    {t("state.loading")}
  </p>
);

const VIEWS = { now: Now, done: Done, crew: Crew, customize: Customize };

/** One tab: there while it is open, or as long as it is to be kept. */
function One({ tab, open, kept, ...props }: TabProps & { tab: InsideTab; open: boolean; kept: boolean }) {
  const held = useTabHeld(props.sessionId, tab);
  if (!open && !kept && !held) return null;
  const View = VIEWS[tab];
  return (
    <div hidden={!open}>
      <TabOf value={tab}>
        <View {...props} />
      </TabOf>
    </div>
  );
}

export function InsideTabs({
  part,
  tab,
  onOpen,
  above,
  ...props
}: Readonly<
  Omit<TabProps, keyof PartProps> & {
    part: PartProps;
    tab: InsideTab;
    onOpen: (tab: InsideTab) => void;
    /** What keeps it from working, above every tab. */
    above: ReactNode;
  }
>) {
  const panel = useId();
  const box = useRef<HTMLDivElement>(null);
  const large = part.size === "page";
  const [customized, setCustomized] = useState(false);
  if (tab === "customize" && !customized) setCustomized(true);
  const shown = useRef(tab);
  useLayoutEffect(() => {
    if (shown.current === tab) return;
    shown.current = tab;
    // Another tab begins at its top.
    const scroller = box.current && scrollerOf(box.current);
    if (scroller) scroller.scrollTop = 0;
  }, [tab]);
  return (
    <>
      <div className="flex flex-col gap-2 px-4 py-2 empty:hidden">{above}</div>
      {!part.retired && (
        <div data-inside-head="" className={cn(large && "sticky top-12 z-10 bg-background")}>
          <Tabs open={tab} onOpen={onOpen} panel={panel} label={t("inside.title", { name: part.name })} />
        </div>
      )}
      <div
        ref={box}
        id={panel}
        data-inside-scroll=""
        {...(!part.retired && { role: "tabpanel", "aria-labelledby": `${panel}-${tab}` })}
        // Large, the head stands over what scrolls: what the keyboard comes to stops below it.
        className={cn(
          "overflow-x-clip",
          large ? "[&_*]:scroll-mt-28" : "min-h-0 flex-1 overflow-y-auto overscroll-contain",
        )}
      >
        <Suspense fallback={loading}>
          {(part.retired ? [tab] : TABS).map((one) => (
            <One key={one} {...part} {...props} tab={one} open={one === tab} kept={one === "customize" && customized} />
          ))}
        </Suspense>
      </div>
    </>
  );
}
