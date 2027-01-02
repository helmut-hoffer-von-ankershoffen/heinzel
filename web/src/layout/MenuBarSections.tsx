// The Mac menu bar window's web page (design v3, 3.4 to 3.6 and 5.5): the meetings and calendar column and the plugins'
// column, in one web view the native window draws beside its own header and Chat column. The page asks the server
// (the cards, the week, the widgets), tells the host what it found (sections, check-in proposals waiting for approval,
// the cards for VoiceOver) and obeys the host (shown, refresh, decide, a key).
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { refusedRead, standing } from "@/api/standing";
import { AsOf } from "@/calendar/AsOf";
import { CalendarLink, DayWeek, eventKey, useView, useWeek } from "@/calendar/DayWeek";
import { EventDetail, useEventDetail } from "@/calendar/EventDetail";
import { GlanceSections } from "@/calendar/GlanceSections";
import { MeetingCards, MeetingCardsLoading, MeetingProvider, useMeetingContext } from "@/calendar/MeetingCards";
import { httpsOnly } from "@/calendar/meetings";
import { confirmSchedule } from "@/chat/AgentScheduleReview";
import { useMenuBarWidgets } from "@/components/Contributions";
import { Button } from "@/components/ui/button";
import { MadeInMenuBar } from "@/heinzel/made/MadeInBar";
import { t } from "@/i18n";
import { selectionText } from "./CalendarSummary";
import { MenuBarBoundary } from "./MenuBarBoundary";
import { type NeedItem, postToHost } from "./menuBarHost";

export type SectionsLayout = { meetings: string[]; plugins: string[] | null };

/** `?layout=sections&meetings=meetings,calendar&plugins=clock:zones,…`; null for the old single pane. */
export function menuBarLayout(location: Location = window.location): SectionsLayout | null {
  const params = new URLSearchParams(location.search);
  if (params.get("layout") !== "sections") return null;
  const list = (name: string) =>
    (params.get(name) ?? "")
      .split(",")
      .map((part) => part.trim())
      .filter(Boolean);
  return {
    meetings: params.has("meetings") ? list("meetings") : ["meetings", "calendar"],
    plugins: params.has("plugins") ? list("plugins") : null,
  };
}

const warned = new Set<string>();

/** The ids the host names for a column: an array, or the comma-separated query value that Mac apps up to 0.9.78 send
 * in the panel event. Anything else (null, an object, a number) is ignored and logged once; non-string items are dropped. */
export function sectionIds(value: unknown, field: string): string[] | undefined {
  if (value === undefined || value === null) return undefined;
  if (typeof value === "string")
    return value
      .split(",")
      .map((part) => part.trim())
      .filter(Boolean);
  if (Array.isArray(value)) return value.filter((item): item is string => typeof item === "string" && item !== "");
  if (!warned.has(field)) {
    warned.add(field);
    console.warn(`menu bar: ignored the host's ${field} value`, value);
  }
  return undefined;
}
type PanelDetail = {
  shown?: boolean;
  /** string[] from the host; see sectionIds for the shapes older hosts send. */
  meetings?: unknown;
  plugins?: unknown;
  refresh?: "meetings";
  decide?: { id: string; approve: boolean };
  key?: string;
};

/** The host's messages to the page: `window.dispatchEvent(new CustomEvent("heinzel:panel", { detail }))`. */
export function usePanelEvents(handler: (detail: PanelDetail) => void) {
  const latest = useRef(handler);
  latest.current = handler;
  useEffect(() => {
    const listen = (event: Event) => latest.current((event as CustomEvent<PanelDetail>).detail ?? {});
    window.addEventListener("heinzel:panel", listen);
    return () => window.removeEventListener("heinzel:panel", listen);
  }, []);
}

/**
 * Check-in proposals of Heinzels that wait: kind `schedule`, read per waiting Heinzel (design v3, 5.6). A read that
 * fails is an error, never an empty list: "nothing waits" would hide what does.
 */
export function useNeeds(enabled: boolean) {
  return useQuery<NeedItem[]>({
    queryKey: keys.menubar.needs,
    enabled,
    refetchInterval: 60_000,
    retry: false,
    queryFn: async () => {
      const list = await unwrap(api.GET("/heinzel/sessions"));
      const waiting = (list.sessions ?? []).filter((session) => session.waiting_count > 0);
      const found = await Promise.all(
        waiting.map(async (session) => {
          const page = await unwrap(
            api.GET("/heinzel/agent-schedules", {
              params: { query: { session_id: session.session_id, cursor: 0, limit: 20 } },
            }),
          );
          return (page.items ?? [])
            .filter((item) => item.status === "proposed")
            .map(
              (item): NeedItem => ({
                id: `schedule:${session.session_id}:${item.binding.request_id}`,
                kind: "schedule",
                session: session.session_id,
                name: session.name,
                title: t("calendar.needs.title", { name: session.name }),
                detail: t("calendar.needs.detail", { minutes: Math.round(item.binding.cadence_seconds / 60) }),
                rev: String(item.binding.contract_revision),
              }),
            );
        }),
      );
      return found.flat();
    },
  });
}

/** Approve one proposal the way the review card does; the outcome goes back to the host. */
export async function decideSchedule(
  item: NeedItem,
  client: ReturnType<typeof useQueryClient>,
): Promise<{ ok: boolean; message: string }> {
  const request = item.id.split(":").slice(2).join(":");
  try {
    const page = await api.GET("/heinzel/agent-schedules", {
      params: { query: { session_id: item.session, cursor: 0, limit: 20 } },
    });
    const found = page.data?.items.find((entry) => entry.binding.request_id === request && entry.status === "proposed");
    if (!found) throw new Error("The terms changed");
    await confirmSchedule(item.session, found.binding, client);
    await client.invalidateQueries({ queryKey: keys.menubar.needs });
    return { ok: true, message: "" };
  } catch {
    return { ok: false, message: t("calendar.needs.changed") };
  }
}

function Page({ layout }: { layout: SectionsLayout }) {
  const state = useMeetingContext();
  const [agendaPress, setAgendaPress] = useState<number | null>(null);
  useEffect(() => {
    const end = ({ pointerId }: PointerEvent) => setAgendaPress((held) => (held === pointerId ? null : held));
    const clear = () => setAgendaPress(null);
    window.addEventListener("pointerup", end, true);
    window.addEventListener("pointercancel", end, true);
    window.addEventListener("blur", clear);
    return () => {
      window.removeEventListener("pointerup", end, true);
      window.removeEventListener("pointercancel", end, true);
      window.removeEventListener("blur", clear);
    };
  }, []);
  const client = useQueryClient();
  const [panel, setPanel] = useState<{ shown: boolean; meetings: string[]; plugins: string[] | null }>({
    shown: true,
    meetings: layout.meetings,
    plugins: layout.plugins,
  });
  const [offset, setOffset] = useState(0);
  const [view, setView] = useView();
  const week = useWeek(offset, panel.shown);
  const read = standing(week);
  const detail = useEventDetail<NonNullable<ReturnType<typeof useWeek>["data"]>["events"][number]>(read.shown);
  const widgets = useMenuBarWidgets();
  const needs = useNeeds(panel.shown);
  const shownNeeds = useRef<NeedItem[]>([]);
  shownNeeds.current = needs.data ?? [];
  // An initial meetings answer can resize the card above a row before the browser delivers its click.
  const layoutCards = agendaPress === null ? state?.cards : undefined;
  const url = (() => {
    const web = week.data?.web;
    if (web) {
      const today = new Date().toLocaleDateString("en-CA", { timeZone: week.data?.timezone ?? undefined });
      return httpsOnly(view === "today" ? (web.days[today] ?? web.week) : web.week);
    }
    return httpsOnly(layoutCards?.web_today);
  })();
  usePanelEvents((detail) => {
    const meetings = sectionIds(detail.meetings, "meetings");
    const plugins = sectionIds(detail.plugins, "plugins");
    if (detail.shown === false) setAgendaPress(null);
    if (typeof detail.shown === "boolean" || meetings || plugins)
      setPanel((current) => ({
        shown: detail.shown ?? current.shown,
        meetings: meetings ?? current.meetings,
        plugins: plugins ?? current.plugins,
      }));
    if (detail.refresh === "meetings") void client.invalidateQueries({ queryKey: keys.org.meetings });
    if (detail.key === "calendar" && url) postToHost({ type: "open-url", url });
    if (detail.decide) {
      const item = shownNeeds.current.find((entry) => entry.id === detail.decide?.id);
      if (item && detail.decide.approve)
        void decideSchedule(item, client).then((outcome) =>
          postToHost({ type: "needs-result", id: item.id, ok: outcome.ok, message: outcome.message }),
        );
    }
  });
  // What the host needs to know: the sections for its Settings, the proposals for "Needs you", the cards to speak.
  const catalogue = JSON.stringify(
    widgets.entries.map((entry, index) => ({
      id: entry.id,
      title: entry.title || (entry.widget && "title" in entry.widget ? entry.widget.title : entry.id),
      plugin: entry.plugin ?? null,
      size: entry.menu_bar ?? "medium",
      order: index,
    })),
  );
  useEffect(() => {
    postToHost({ type: "sections", items: JSON.parse(catalogue) });
  }, [catalogue]);
  // The Mac app keeps its list while a read fails, and approving reads the proposal anew. A refused sign-in ends it.
  const needsJson = needs.data ? JSON.stringify(needs.data) : refusedRead(needs.error) ? "[]" : null;
  useEffect(() => {
    if (needsJson !== null) postToHost({ type: "needs", items: JSON.parse(needsJson) });
  }, [needsJson]);
  const cards = state?.cards;
  useEffect(() => {
    // biome-ignore lint/suspicious/noThenProperty: the host message names the answer's own field
    if (cards) postToHost({ type: "meetings", first: cards.first, then: cards.then }); // NOSONAR: the answer's own field
  }, [cards]);
  const showMeetings = panel.meetings.includes("meetings");
  const showCalendar = panel.meetings.includes("calendar");
  const plugins = panel.plugins;
  const hasPlugins = plugins === null ? widgets.entries.length > 0 : plugins.length > 0;
  const shownWidgets =
    plugins === null ? widgets.entries.length : widgets.entries.filter((entry) => plugins.includes(entry.id)).length;
  return (
    <div
      className={
        hasPlugins ? "grid grid-cols-1 gap-4 min-[600px]:grid-cols-[minmax(0,1fr)_minmax(0,0.75fr)]" : "space-y-4"
      }
    >
      <div className="min-w-0 space-y-4">
        {detail.event ? (
          <EventDetail
            inline
            event={detail.event}
            zone={week.data?.timezone ?? null}
            webLabel={week.data?.web?.label ?? state?.cards?.web_label}
            answerable={!!week.data?.answerable}
            since={read.since}
            onAnswered={detail.replace}
            onClose={detail.close}
          />
        ) : (
          showMeetings && (
            <MenuBarBoundary name={t("calendar.window.meetings")}>
              {agendaPress === null ? <MeetingCards variant="window" /> : <MeetingCardsLoading />}
            </MenuBarBoundary>
          )
        )}
        {showCalendar && (
          <MenuBarBoundary name={t("calendar.title")}>
            <section
              aria-label={t("calendar.title")}
              className="space-y-1"
              onPointerDownCapture={(press) => {
                if (!press.isPrimary || press.button !== 0) return;
                const eventRow = press.target instanceof Element && press.target.closest("[data-calendar-event]");
                setAgendaPress(state?.query.isPending && eventRow ? press.pointerId : null);
              }}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-[13px] font-medium tracking-wide uppercase">
                  {t("calendar.title")}
                  {!!layoutCards?.unanswered && (
                    <span className="ml-2 normal-case">
                      {t("calendar.answer.waiting", { count: layoutCards.unanswered })}
                    </span>
                  )}
                </h2>
                <CalendarLink
                  week={week.data}
                  view={view}
                  offset={0}
                  fallback={url ? { label: layoutCards?.web_label, url } : null}
                />
              </div>
              <AsOf since={read.since} zone={week.data?.timezone ?? null} />
              <DayWeek
                week={week}
                offset={offset}
                setOffset={setOffset}
                now={state?.now ?? Date.now()}
                view={view}
                setView={setView}
                paging={false}
                selected={detail.event ? eventKey(detail.event) : null}
                onSelect={detail.open}
              />
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-muted-foreground">
                <span>{selectionText(week.data)}</span>
                <Button type="button" variant="ghost" size="sm" onClick={() => postToHost({ type: "open-calendar" })}>
                  {t("calendar.window.openInApp")}
                </Button>
              </div>
            </section>
          </MenuBarBoundary>
        )}
        <MenuBarBoundary name={t("made.yours")}>
          <MadeInMenuBar />
        </MenuBarBoundary>
      </div>
      {hasPlugins && (
        <div className="min-w-0">
          <MenuBarBoundary name={t("calendar.glance.title")}>
            {shownWidgets > 0 ? (
              <GlanceSections
                ids={plugins ?? undefined}
                onOpen={() => postToHost({ type: "open", path: "/" })}
                onDetail={(path) => postToHost({ type: "open", path })}
              />
            ) : (
              <WidgetsReason widgets={widgets} ids={plugins ?? []} />
            )}
          </MenuBarBoundary>
        </div>
      )}
    </div>
  );
}

/** The widget column when none of its widgets can be shown: why, never an empty column (owner report of 2026-12-08). */
export function WidgetsReason({ widgets, ids }: { widgets: ReturnType<typeof useMenuBarWidgets>; ids: string[] }) {
  const text =
    widgets.status === "pending"
      ? t("calendar.widgetsLoading")
      : widgets.status === "error"
        ? t("calendar.widgetsFailed", { reason: widgets.error ?? t("calendar.unavailable") })
        : t("calendar.widgetsMissing", { ids: ids.join(", ") });
  return (
    <section aria-label={t("calendar.glance.title")} className="rounded-xl border border-border bg-card p-3 text-sm">
      <p role="status">{text}</p>
    </section>
  );
}

/** The page root of `surface=menubar-calendar&layout=sections`. */
export function MenuBarSections({ layout }: { layout: SectionsLayout }) {
  const root = useRef<HTMLElement>(null);
  useEffect(() => postToHost({ type: "ready" }), []);
  useEffect(() => {
    const node = root.current;
    if (!node) return;
    const report = () => postToHost({ type: "height", value: Math.ceil(node.getBoundingClientRect().height) });
    const observer = new ResizeObserver(report);
    observer.observe(node);
    report();
    return () => observer.disconnect();
  }, []);
  return (
    <main ref={root} aria-label={t("calendar.window.label")} className="p-3 text-ui text-foreground">
      <MeetingProvider>
        <MenuBarBoundary name={t("calendar.window.label")} report>
          <Page layout={layout} />
        </MenuBarBoundary>
      </MeetingProvider>
    </main>
  );
}
