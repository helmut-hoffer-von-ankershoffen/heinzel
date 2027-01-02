// The day and the week under the cards (design v3, 3.5 and 7.2): a Today | Week switch, week paging in the app, the
// day groups with the "now" line, and a link to the calendar's own web page. The rows moved here from CalendarPanel.

import { useQuery } from "@tanstack/react-query";
import {
  CakeSlice,
  CalendarDays,
  CalendarRange,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  ExternalLink,
  type LucideIcon,
  Moon,
  Plane,
  Video,
} from "lucide-react";
import { type ReactNode, useEffect, useId, useState } from "react";
import { afresh } from "@/api/afresh";
import { readDeadline } from "@/api/deadline";
import { keys } from "@/api/keys";
import { readInTurn } from "@/api/readTurns";
import { ReadError, standing } from "@/api/standing";
import { token } from "@/api/token";
import { PaneAction } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented";
import { t } from "@/i18n";
import {
  clock,
  type Day,
  type DayEvent,
  dateLabel,
  dayKey,
  groupWeek,
  nextEvent,
  nowIndex,
  rowState,
  rowTimes,
  weekCaption,
} from "@/layout/agendaModel";
import { spanText } from "@/layout/calendarModel";
import { conferenceLink, conferenceProvider } from "@/lib/conferenceLink";
import { cn } from "@/lib/utils";
import { AnswerMark, LOOK, lookOf, settled } from "./answer";
import type { CardEvent } from "./meetings";
import { httpsOnly, openUrl } from "./meetings";
import { SuggestionRow } from "./SuggestionRow";
import { dayOf, type Suggestion, useSuggestions, weeksAhead } from "./suggestions";
import { ColorDot, dayPlaces, PlaceEditor, PlaceMarkers } from "./WorkingLocation";

export type Event = CardEvent & {
  calendar_id?: string | null;
  /** hz's one short line for `location`, as the countdown shows it. */
  where?: string | null;
  /** `aside`: I go to another one at that time; `open`: another accepted one starts with it and I have not chosen. */
  choice?: "aside" | "open" | null;
};
export type Week = {
  timezone: string | null;
  since: string;
  until: string;
  events: Event[];
  problem: string | null;
  fix: string | null;
  calendars?: { id: string; title: string; primary: boolean }[] | null;
  /** Ids of the calendars switched off on the server; every other calendar is read. */
  excluded?: string[];
  adapter?: string | null;
  warnings?: string[];
  /** Why there is nothing to choose: the connector lists no calendars, so only its main one is read (k5azd). */
  sources_note?: string | null;
  /** The calendar's own web addresses for this week (contract 2); absent for a connector without them. */
  web?: { label: string; week: string; days: Record<string, string> } | null;
  /** Whether the connector can set a day's working location; absent or false: the marker is read-only. */
  working_location_editable?: boolean;
  /** Whether an invitation can be answered from here. */
  answerable?: boolean;
};

export const eventKey = (event: Event) => JSON.stringify([event.calendar_id ?? null, event.id, event.start]);

/** The week at `offset` (0 = this week); the selection lives on the server, so every surface reads the same one. */
export function useWeek(offset: number, enabled = true) {
  return useQuery<Week>({
    queryKey: keys.org.calendar(offset),
    // The query aborts its older read when it is cancelled or superseded, so a stale response never overwrites newer data.
    queryFn: async ({ signal }): Promise<Week> => {
      const url = new URL("/api/org/calendar", window.location.origin);
      url.searchParams.set("offset", String(offset));
      const response = await readInTurn(
        new Request(url, {
          signal: readDeadline(signal),
          cache: "no-store",
          headers: { Authorization: `Bearer ${token() ?? ""}`, ...afresh() },
        }),
      );
      if (!response.ok) throw new ReadError(response.status, t("calendar.unavailable"));
      return (await response.json()) as Week;
    },
    refetchInterval: 60_000,
    enabled,
    retry: false,
  });
}

export type View = "today" | "week";
const VIEW_KEY = "hz.calendar.view";

/** Today or Week, kept in this browser's storage. */
export function useView(): [View, (view: View) => void] {
  const [view, setView] = useState<View>(() => (localStorage.getItem(VIEW_KEY) === "week" ? "week" : "today"));
  useEffect(() => {
    localStorage.setItem(VIEW_KEY, view);
  }, [view]);
  return [view, setView];
}

const DECLINED_KEY = "hz.calendar.declined";

/** Whether declined meetings are listed, kept in this browser's storage; off until switched on. */
export function useDeclined(): [boolean, (shown: boolean) => void] {
  const [shown, setShown] = useState(() => localStorage.getItem(DECLINED_KEY) === "shown");
  useEffect(() => {
    localStorage.setItem(DECLINED_KEY, shown ? "shown" : "hidden");
  }, [shown]);
  return [shown, setShown];
}

/** Brings Today to the top of the list; no smooth scrolling for people who asked for less motion. */
function showToday(node: HTMLElement | null) {
  const scroller = node?.closest<HTMLElement>("[data-calendar-scroll]");
  if (!node || !scroller) return;
  const calm = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  scroller.scrollTo?.({
    top:
      scroller.scrollTop + node.getBoundingClientRect().top - scroller.getBoundingClientRect().top - scroller.clientTop,
    behavior: calm ? "auto" : "smooth",
  });
}

/** "Open in Google Calendar" for the shown day or week; `⌘G` where the host says so. */
export function CalendarLink({
  week,
  view,
  offset,
  fallback = null,
}: {
  week: Week | undefined;
  view: View;
  offset: number;
  /** Today's day view from the meeting answer, for a calendar whose week read carries no web addresses. */
  fallback?: { label?: string | null; url: string } | null;
}) {
  const web = week?.web;
  let link: { label: string; url: string | null } | null = null;
  if (web) {
    const today = new Date().toLocaleDateString("en-CA", {
      timeZone: week?.timezone ?? undefined,
    });
    link = {
      label: web.label,
      url: httpsOnly(view === "today" && offset === 0 ? (web.days[today] ?? web.week) : web.week),
    };
  } else if (fallback?.label) link = { label: fallback.label, url: fallback.url };
  if (!link?.url) return null;
  const { label, url } = link;
  return (
    <Button type="button" variant="ghost" size="sm" className="pointer-coarse:min-h-11" onClick={() => openUrl(url)}>
      <ExternalLink aria-hidden="true" />
      {t("calendar.openDay", { label })}
    </Button>
  );
}

export function DayWeek({
  week,
  offset,
  setOffset,
  now,
  view,
  setView,
  paging,
  onSelect,
  selected,
  disabled = false,
}: {
  week: ReturnType<typeof useWeek>;
  offset: number;
  setOffset: (offset: number) => void;
  now: number;
  view: View;
  setView: (view: View) => void;
  /** Week paging belongs to the app's sidebar; the menu bar window shows this week only. */
  paging: boolean;
  /** The row is the opener: the focus goes back to it when the details close (WebKit does not focus a clicked button). */
  onSelect: (event: Event, row: HTMLElement) => void;
  selected?: string | null;
  disabled?: boolean;
}) {
  const { shown: read, act } = standing(week);
  const data = read && week.data && !week.data.problem ? week.data : undefined;
  // A calendar that could not be read may hold meetings: an empty day is then not "no events".
  const unread = Boolean(data?.warnings?.length);
  const [declined, setDeclined] = useDeclined();
  const refused = data?.events.filter((event) => lookOf(event) === "declined").length ?? 0;
  const suggested = useSuggestions(act).data ?? [];
  const days = data
    ? groupWeek({
        events: declined ? data.events : data.events.filter((event) => lookOf(event) !== "declined"),
        since: data.since,
        until: data.until,
        now,
        tz: data.timezone,
        keep: suggested.map((one) => dayOf(one, data.timezone)),
      })
    : [];
  const today = days.find((day) => day.relation === "today");
  const shown = view === "today" && offset === 0 && today ? [today] : days;
  // One that stands on a day that is not on the screen would wait unseen.
  const hidden = data && suggested.find((one) => !shown.some((day) => day.key === dayOf(one, data.timezone)));
  return (
    <section aria-label={t("calendar.agenda")} className="space-y-1">
      <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
        <div className="w-44 max-w-full">
          <SegmentedControl
            legend={t("calendar.view.label")}
            value={view}
            onSelect={setView}
            selectOnArrow
            segments={[
              {
                value: "today",
                label: t("calendar.today"),
                icon: CalendarDays,
              },
              {
                value: "week",
                label: t("calendar.view.week"),
                icon: CalendarRange,
              },
            ]}
          />
        </div>
        {paging && view === "week" && (
          <div className="flex items-center gap-1">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("calendar.previousWeek")}
              title={t("calendar.previousWeek")}
              disabled={disabled || offset <= -52}
              className="pointer-coarse:size-11"
              onClick={() => setOffset(offset - 1)}
            >
              <ChevronLeft aria-hidden="true" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={disabled || offset === 0}
              className="pointer-coarse:min-h-11"
              onClick={() => setOffset(0)}
            >
              {offset === 0 || !data ? t("calendar.view.thisWeek") : weekCaption(data.since, data.until, data.timezone)}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={t("calendar.nextWeek")}
              title={t("calendar.nextWeek")}
              disabled={disabled || offset >= 52}
              className="pointer-coarse:size-11"
              onClick={() => setOffset(offset + 1)}
            >
              <ChevronRight aria-hidden="true" />
            </Button>
          </div>
        )}
      </div>
      {refused > 0 && (
        <label className="inline-flex min-h-8 items-center gap-2 text-sm text-muted-foreground pointer-coarse:min-h-11">
          <input type="checkbox" checked={declined} onChange={(event) => setDeclined(event.target.checked)} />
          {t("calendar.showDeclined", { count: refused })}
        </label>
      )}
      {hidden && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-auto min-h-8 justify-start text-left whitespace-normal pointer-coarse:min-h-11"
          disabled={disabled || !paging}
          onClick={() => {
            setView("week");
            setOffset(offset + weeksAhead(dayOf(hidden, data.timezone), dayKey(Date.parse(data.since), data.timezone)));
          }}
        >
          {t("calendar.suggestion.elsewhere", { title: hidden.title, date: dateLabel(dayOf(hidden, data.timezone)) })}
        </Button>
      )}
      {week.isPending ? (
        <p className="pt-2">{t("calendar.loading")}</p>
      ) : !read ? (
        <p className="pt-2">{t("calendar.unavailable")}</p>
      ) : !data ? null : shown.length === 0 ? (
        <p className="pt-2 text-sm text-muted-foreground">
          {t(unread ? "calendar.noEventsRead" : "calendar.noEventsWeek")}
        </p>
      ) : (
        <>
          {!today && view === "today" && (
            <p className="pt-2 text-sm text-muted-foreground">{weekCaption(data.since, data.until, data.timezone)}</p>
          )}
          <ol aria-label={t("calendar.agenda")}>
            {shown.map((day) => (
              <DayGroup
                key={day.key}
                day={day}
                now={now}
                tz={data.timezone}
                selected={selected ?? null}
                onOpen={onSelect}
                scroll={view === "week"}
                editable={!!data.working_location_editable && act}
                act={act}
                unread={unread}
                suggested={suggested.filter((one) => dayOf(one, data.timezone) === day.key)}
              />
            ))}
          </ol>
        </>
      )}
    </section>
  );
}

function DayGroup({
  day,
  now,
  tz,
  selected,
  onOpen,
  scroll,
  editable = false,
  act = true,
  unread = false,
  suggested = [],
}: {
  day: Day<Event>;
  now: number;
  tz: string | null;
  selected: string | null;
  onOpen: (event: Event, row: HTMLElement) => void;
  scroll: boolean;
  editable?: boolean;
  /** The week is fresh: a meeting can be joined from its row. */
  act?: boolean;
  unread?: boolean;
  /** What Heinzels would put into this day. */
  suggested?: Suggestion[];
}) {
  const isToday = day.relation === "today";
  const id = `agenda-day-${day.key}`;
  const relation = day.relation && t(`calendar.${day.relation}`);
  const listed = day.events.filter((item) => item.event.kind !== "working_location");
  // A working location is a marker in the header, once per place however many calendars list it; never a row.
  const places = dayPlaces(day.events, tz);
  const [editing, setEditing] = useState(false);
  const editor = useId();
  // Whole-day rows (and the middle days of multi-day events) stay pinned under the day header while the timed rows
  // of that day scroll beneath them; the section bounds the sticky block, so it leaves with its day.
  const allDay = listed.filter((item) => rowTimes(item, tz).allDay);
  const timed = listed.filter((item) => !rowTimes(item, tz).allDay);
  const split = isToday ? nowIndex(timed, now) : -1;
  const next = isToday ? nextEvent(listed, now, settled) : undefined;
  const rows = (items: DayEvent<Event>[]): ReactNode =>
    items.length > 0 && (
      <ul className="space-y-1">
        {items.map((item) => (
          <EventRow
            key={`${eventKey(item.event)}:${item.edge}`}
            item={item}
            tz={tz}
            now={now}
            dim={day.tense === "today" && rowState(item.event, now).state === "past"}
            next={next === item}
            chosen={selected === eventKey(item.event)}
            act={act}
            onOpen={onOpen}
          />
        ))}
      </ul>
    );
  return (
    <li>
      <section
        aria-labelledby={id}
        aria-current={isToday ? "date" : undefined}
        ref={isToday && scroll ? showToday : undefined}
        className={cn(day.tense === "past" && "text-muted-foreground")}
      >
        {/* The 1px shadow in the background colour seals a fractional bottom edge, so no row peeks out below it. */}
        <div data-day-pinned="" className="sticky top-0 z-10 bg-background shadow-[0_1px_0_0_var(--color-background)]">
          <h3
            id={id}
            className={cn(
              "flex items-center gap-1.5 py-2 text-[13px] font-medium tracking-wide uppercase",
              isToday ? "text-foreground" : "text-muted-foreground",
            )}
          >
            {isToday && <span className="size-2 rounded-full bg-primary" aria-hidden="true" />}
            {relation ? t("calendar.dayHeader", { relation, date: day.date }) : day.date}
            <PlaceMarkers
              places={places}
              editable={editable}
              open={editing}
              onToggle={() => setEditing(!editing)}
              date={day.date}
              editor={editor}
            />
          </h3>
          {editable && editing && (
            <PlaceEditor
              id={editor}
              day={day.key}
              date={day.date}
              current={places.length === 1 ? (places[0]?.place ?? null) : null}
              onDone={() => setEditing(false)}
            />
          )}
          {allDay.length > 0 && <div className="pb-1">{rows(allDay)}</div>}
        </div>
        {listed.length === 0 ? (
          <p className="pb-2 text-sm text-muted-foreground">
            {t(unread ? "calendar.noEventsRead" : "calendar.noEventsToday")}
          </p>
        ) : (
          <>
            {rows(timed.slice(0, split === -1 ? undefined : split))}
            {isToday && <NowLine now={now} tz={tz} />}
            {split !== -1 && rows(timed.slice(split))}
          </>
        )}
        {suggested.length > 0 && (
          <ul aria-label={t("calendar.suggestion.list")} className="space-y-1 pt-1 pb-2">
            {suggested.map((one) => (
              <SuggestionRow key={one.hand_id} one={one} tz={tz} act={act} />
            ))}
          </ul>
        )}
      </section>
    </li>
  );
}

function NowLine({ now, tz }: { now: number; tz: string | null }) {
  const time = clock(now, tz);
  return (
    <div className="my-1 flex items-center gap-2 text-xs text-primary tabular-nums">
      <hr aria-label={t("calendar.nowAt", { time })} className="m-0 h-px flex-1 border-0 bg-primary" />
      <span aria-hidden="true">{time}</span>
      <span className="h-px flex-1 bg-primary" aria-hidden="true" />
    </div>
  );
}

function EventRow({
  item,
  tz,
  now,
  dim,
  next,
  chosen,
  act,
  onOpen,
}: {
  item: DayEvent<Event>;
  tz: string | null;
  now: number;
  dim: boolean;
  next: boolean;
  chosen: boolean;
  act: boolean;
  onOpen: (event: Event, row: HTMLElement) => void;
}) {
  const { event } = item;
  const kind: Kind = event.kind ?? "default";
  const meeting = isMeeting(event);
  const look = lookOf(event);
  const KindIcon = KIND_ICON[kind];
  const kindLabel = meeting ? null : t(`calendar.kind.${kind}` as "calendar.kind.task");
  const join = meeting ? conferenceLink(event.conference_url) : null;
  const times = rowTimes(item, tz);
  const state = rowState(event, now);
  // Only a plan of mine runs; one not answered or declined goes on without me.
  const running = meeting && state.state === "running" && (look === "settled" || look === "maybe");
  const title = event.title || t("calendar.noTitle");
  const left = t("calendar.left", { span: spanText(state.minutesLeft) });
  const startsIn = t("calendar.startsIn", { span: spanText(state.startsIn) });
  const where = [event.rooms?.[0] ?? event.where ?? event.location, conferenceProvider(event.conference_url)]
    .filter(Boolean)
    .join(" · ");
  return (
    <li
      className={cn(
        "flex items-start gap-1 border-l-2 border-transparent",
        running && "border-primary",
        // Never hatched: that is a meeting you said maybe to.
        kind === "focus_time" && "border-muted-foreground/40 text-muted-foreground",
        kind === "out_of_office" && "border-warn bg-warn/10",
        (dim || event.choice === "aside") && "text-muted-foreground",
        event.choice === "aside" && "pl-6",
      )}
    >
      <button
        type="button"
        aria-pressed={chosen}
        data-calendar-event=""
        data-look={meeting ? look : undefined}
        className={cn(
          "flex min-h-11 min-w-0 flex-1 gap-3 rounded-md p-2 text-left",
          meeting
            ? cn(event.choice === "aside" ? "border border-border" : LOOK[look], "hover:border-foreground")
            : "hover:bg-accent",
          chosen && "ring-2 ring-ring",
        )}
        onClick={(click) => onOpen(event, click.currentTarget)}
      >
        <span className="w-12 shrink-0 text-sm text-muted-foreground tabular-nums">
          {times.allDay ? (
            t("calendar.allDay")
          ) : (
            <>
              <span className="block">{times.top}</span>
              {times.bottom && <span className="block">{times.bottom}</span>}
            </>
          )}
        </span>
        <ColorDot color={event.color} label={event.color_label} />
        <span className="min-w-0 flex-1">
          {kindLabel && (
            <span className="flex items-center gap-1 text-[11px] font-medium tracking-wide uppercase">
              {KindIcon && <KindIcon className="size-3.5 shrink-0" aria-hidden="true" />}
              {kind === "task" && !times.allDay
                ? t("calendar.taskDue", {
                    time: times.top ?? "",
                  })
                : kindLabel}
            </span>
          )}
          <span className={cn("block font-medium break-words", look === "declined" && "line-through")}>{title}</span>
          {meeting && <AnswerMark look={look} />}
          {event.choice && (
            <span data-choice={event.choice} className="block text-[11px] leading-4 font-medium">
              {t(event.choice === "aside" ? "calendar.overlap.aside" : "calendar.overlap.openMark")}
            </span>
          )}
          {where && (
            <span className="block text-sm break-words text-muted-foreground" title={event.location ?? undefined}>
              {where}
            </span>
          )}
          {running && (
            <>
              <span className="mt-0.5 flex items-center gap-2 text-sm">
                <span className="rounded-sm bg-primary px-1.5 text-[11px] font-medium tracking-wide text-primary-foreground uppercase">
                  {t("calendar.now")}
                </span>
                <span className="text-muted-foreground">{left}</span>
              </span>
              <span className="mt-1 block h-0.5 bg-border" aria-hidden="true">
                <span
                  data-progress=""
                  className="block h-0.5 bg-primary"
                  style={{
                    width: `${Math.round(state.fraction * 100)}%`,
                  }}
                />
              </span>
            </>
          )}
          {next && meeting && <span className="block text-sm text-muted-foreground">{startsIn}</span>}
        </span>
      </button>
      {join && act && look !== "declined" && (
        <PaneAction ghost icon={Video} href={join}>
          {joinLabel(event.conference_url)}
        </PaneAction>
      )}
    </li>
  );
}

/** "Join Zoom meeting" for a known tool, else "Join meeting". */
type Kind = NonNullable<Event["kind"]>;

const KIND_ICON: Partial<Record<Kind, LucideIcon>> = {
  focus_time: Moon,
  out_of_office: Plane,
  task: CircleCheck,
  birthday: CakeSlice,
};

/** Only these kinds are meetings: the others never run, count down or offer Join. */
export const isMeeting = (event: Event) => (event.kind ?? "default") === "default" || event.kind === "from_gmail";

function joinLabel(url: string | null | undefined): string {
  const provider = conferenceProvider(url);
  return provider ? t("calendar.joinProvider", { provider }) : t("calendar.join");
}
