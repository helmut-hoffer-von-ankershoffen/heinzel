// The three tabs of "Look inside": Now, Done, Crew (ADR 0242). The panel beside a chat and the Heinzel's own page have
// the same ones. Only the open one is there and reads something. On the page the open one is in the address, so that
// Back goes to the one before and a link leads to it.
import { type KeyboardEvent, lazy, type ReactNode, Suspense, useEffect, useId, useRef } from "react";
import { useLocation, useSearchParams } from "react-router";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { type InsideTab, isTab, openBeside, PARAM, type PartProps, TABS, useBeside } from "./parts";

const Now = lazy(() => import("./now/Now"));
const Done = lazy(() => import("./done/Done"));
const Crew = lazy(() => import("./crew/Crew"));

function Tabs({
  tabs,
  open,
  onOpen,
  panel,
  label,
}: Readonly<{
  tabs: readonly InsideTab[];
  open: InsideTab;
  onOpen: (tab: InsideTab) => void;
  /** The id of what they open. */
  panel: string;
  label: string;
}>) {
  const row = useRef<HTMLDivElement>(null);
  if (tabs.length < 2) return null;
  const move = (event: KeyboardEvent) => {
    const at = tabs.indexOf(open);
    const next = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: tabs.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    const to = (next + tabs.length) % tabs.length;
    row.current?.querySelectorAll<HTMLElement>('[role="tab"]')[to]?.focus();
    const tab = tabs[to];
    if (tab && tab !== open) onOpen(tab);
  };
  return (
    <div ref={row} role="tablist" aria-label={label} className="flex shrink-0 gap-1 border-b border-border px-2">
      {tabs.map((tab) => (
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
            "-mb-px h-auto min-h-11 flex-1 rounded-none border-b-2 hover:bg-transparent focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring",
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

function Open({ tab, now, done, ...props }: PartProps & { tab: InsideTab; now: ReactNode; done?: ReactNode }) {
  if (tab === "done") return <Done {...props}>{done}</Done>;
  if (tab === "crew") return <Crew {...props} />;
  return now ?? <Now {...props} />;
}

const loading = (
  <p role="status" className="px-4 py-4 text-sm text-muted-foreground">
    {t("state.loading")}
  </p>
);

/** Beside the chat, below the panel's own head. `now`: that tab with what only the open chat knows. */
export function BesideTabs({ now, ...props }: Readonly<Omit<PartProps, "size"> & { now: ReactNode }>) {
  const wanted = useBeside();
  const open = TABS.includes(wanted) ? wanted : "now";
  const panel = useId();
  const box = useRef<HTMLDivElement>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: another tab begins at its top
  useEffect(() => {
    if (box.current) box.current.scrollTop = 0;
  }, [open]);
  return (
    <>
      <Tabs tabs={TABS} open={open} onOpen={openBeside} panel={panel} label={t("inside.title", { name: props.name })} />
      <div
        ref={box}
        {...(TABS.length > 1 && { role: "tabpanel", "aria-labelledby": `${panel}-${open}` })}
        id={panel}
        className="min-h-0 flex-1 overflow-x-clip overflow-y-auto overscroll-contain"
      >
        <Suspense fallback={loading}>
          <Open {...props} size="beside" tab={open} now={now} />
        </Suspense>
      </div>
    </>
  );
}

const stay = (go: () => void) => go;
const RETIRED: readonly InsideTab[] = TABS.filter((tab) => tab === "done");

/** On the Heinzel's own page. Of a retired one only what it did is shown. `done`: what the page puts last in that tab. */
export function InsideTabs({
  sessionId,
  name,
  newest,
  retired,
  done,
}: Readonly<Pick<PartProps, "sessionId" | "name" | "newest" | "retired"> & { done?: ReactNode }>) {
  const [params, setParams] = useSearchParams();
  const { key, state } = useLocation();
  const [panel, heading] = [useId(), useId()];
  const section = useRef<HTMLElement>(null);
  const tabs = retired ? RETIRED : TABS;
  const wanted = params.get(PARAM);
  const open = isTab(wanted) && tabs.includes(wanted) ? wanted : (tabs[0] ?? "done");
  // A link to a tab leads to it, not to the top of the page. A tab pressed here moves nothing.
  const led = wanted !== null && (state as { tab?: string } | null)?.tab !== "pressed";
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each address one comes to
  useEffect(() => {
    if (led) section.current?.scrollIntoView?.({ block: "start" });
  }, [key, sessionId]);
  const choose = (tab: InsideTab) =>
    setParams(
      (now) => {
        const next = new URLSearchParams(now);
        next.set(PARAM, tab);
        return next;
      },
      { state: { tab: "pressed" }, preventScrollReset: true },
    );
  if (tabs.length === 0) return null;
  return (
    <section ref={section} aria-labelledby={heading} className="flex scroll-mt-4 flex-col">
      <h2 id={heading} className="pb-1 text-ui font-semibold">
        {t("inside.title", { name })}
      </h2>
      <Tabs tabs={tabs} open={open} onOpen={choose} panel={panel} label={t("inside.title", { name })} />
      <div id={panel} {...(tabs.length > 1 && { role: "tabpanel", "aria-labelledby": `${panel}-${open}` })}>
        <Suspense fallback={loading}>
          <Open
            {...{ sessionId, name, newest, retired }}
            size="page"
            leave={stay}
            toAll={null}
            tab={open}
            now={undefined}
            done={done}
          />
        </Suspense>
      </div>
    </section>
  );
}
