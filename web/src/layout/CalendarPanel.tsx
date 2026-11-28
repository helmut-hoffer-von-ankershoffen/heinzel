import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  Bell,
  BellOff,
  BellRing,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  type LucideIcon,
  Play,
  Plug,
  Stethoscope,
  Trash2,
  TriangleAlert,
  Video,
  X,
} from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { stream } from "@/api/stream";
import { token } from "@/api/token";
import { OperationDialog } from "@/components/OperationDialog";
import { PaneAction, PaneActions, PaneTitle } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
import { conferenceLink, conferenceProvider } from "@/lib/conferenceLink";
import { requestOperation } from "@/lib/operationRun";
import { cn } from "@/lib/utils";
import {
  clock,
  type Day,
  type DayEvent,
  groupWeek,
  nextEvent,
  nowIndex,
  rowState,
  rowTimes,
  weekCaption,
} from "./agendaModel";
import { spanText } from "./calendarModel";
import { SignInProblem } from "./SignInProblem";
import { CONNECTORS } from "./settingsSections";

type Person = { name?: string | null; email?: string | null };
type Event = {
  id: string;
  calendar_id?: string | null;
  title: string;
  start: string;
  end: string;
  all_day: boolean;
  conference_url?: string | null;
  url?: string | null;
  location?: string | null;
  organizer?: Person | null;
  attendees?: Person[];
  response?: "accepted" | "declined" | "tentative" | "pending" | null;
};
type Week = {
  timezone: string | null;
  since: string;
  until: string;
  events: Event[];
  problem: string | null;
  fix: string | null;
  calendars?: { id: string; title: string; primary: boolean }[] | null;
  adapter?: string | null;
  warnings?: string[];
};
/** Who delivers reminders: the background service (owner daemon) or the separate worker of older installs. */
type ReminderStatus = { enabled: boolean; service: string; owner?: string | null; unit?: string | null };
/** The separate reminder service was changed outside Heinzel: Heinzel leaves it alone, Doctor says what to do. */
const changedOutside = (service: string) => service === "changed" || service === "unverified";
type CalendarSelection = { adapter: string; excluded: string[] };

function savedSelection(adapter?: string): CalendarSelection {
  try {
    const selectedAdapter = adapter ?? localStorage.getItem("hz.calendar.adapter") ?? "";
    const raw: unknown = JSON.parse(localStorage.getItem(`hz.calendar.excluded.${selectedAdapter}`) ?? "[]");
    const ids = Array.isArray(raw)
      ? raw.filter((id): id is string => typeof id === "string" && id.length > 0 && [...id].length <= 1024)
      : [];
    return { adapter: selectedAdapter, excluded: [...new Set(ids)].slice(0, 100) };
  } catch {
    return { adapter: adapter ?? "", excluded: [] };
  }
}

const eventKey = (event: Event) => JSON.stringify([event.calendar_id ?? null, event.id, event.start]);

/** The client clock at `interval` resolution; the agenda re-derives Now from it. */
function useNow(interval: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), interval);
    return () => window.clearInterval(id);
  }, [interval]);
  return now;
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

export function CalendarPanel({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [selection, setSelection] = useState<CalendarSelection>(() => savedSelection());
  const [showCalendars, setShowCalendars] = useState(false);
  const now = useNow(60_000);
  const week = useQuery<Week>({
    queryKey: ["org", "calendar", offset, selection],
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[2] === offset && previous?.adapter === selection.adapter ? previous : undefined,
    // The query aborts its older read when it is cancelled or superseded, so a stale response never overwrites newer data.
    queryFn: async ({ signal }): Promise<Week> => {
      if (selection.adapter && selection.excluded.length) {
        return stream<Week>("/org/calendar-selection", {}, () => {}, signal, { selection: { offset, ...selection } });
      }
      const url = new URL("/api/org/calendar", window.location.origin);
      url.searchParams.set("offset", String(offset));
      const response = await fetch(
        new Request(url, {
          signal,
          cache: "no-store",
          headers: { Authorization: `Bearer ${token() ?? ""}` },
        }),
      );
      if (!response.ok) throw new Error(t("calendar.unavailable"));
      return (await response.json()) as Week;
    },
    refetchInterval: 60_000,
    retry: false,
  });
  useEffect(() => {
    const adapter = week.data?.adapter;
    if (adapter && selection.adapter !== adapter) {
      const saved = savedSelection(adapter);
      if (saved.excluded.length) setSelection(saved);
    }
  }, [week.data?.adapter, selection.adapter]);
  const toggleCalendar = (id: string, checked: boolean) => {
    const { adapter, calendars } = week.data ?? {};
    if (!adapter || !calendars) return;
    const previous = new Set(selection.adapter === adapter ? selection.excluded : savedSelection(adapter).excluded);
    const excluded = calendars.flatMap((calendar) =>
      (calendar.id === id ? !checked : previous.has(calendar.id)) ? [calendar.id] : [],
    );
    const next = { adapter, excluded };
    try {
      localStorage.setItem("hz.calendar.adapter", adapter);
      localStorage.setItem(`hz.calendar.excluded.${adapter}`, JSON.stringify(excluded));
    } catch {
      /* The choice still applies for this open pane. */
    }
    setSelected(null);
    setSelection(next);
  };
  const reminders = useQuery({
    queryKey: ["org", "calendar-reminders-status"],
    queryFn: async (): Promise<ReminderStatus> => {
      const url = new URL("/api/org/calendar-reminders-status", window.location.origin);
      const response = await fetch(
        new Request(url, {
          headers: { Authorization: `Bearer ${token() ?? ""}` },
        }),
      );
      if (!response.ok) throw new Error(t("calendar.reminderStatusFailed"));
      return (await response.json()) as ReminderStatus;
    },
    refetchInterval: 60_000,
    retry: false,
  });
  const data = week.data && !week.data.problem ? week.data : undefined;
  const events = week.isPlaceholderData
    ? data?.events.filter((event) => !event.calendar_id || !selection.excluded.includes(event.calendar_id))
    : data?.events;
  const chosen = events?.find((event) => eventKey(event) === selected);
  const days = data
    ? groupWeek({ events: events ?? [], since: data.since, until: data.until, now, tz: data.timezone })
    : [];
  const today = days.find((day) => day.relation === "today");
  // Reminders run in the background service, so turning it on (or resuming it) is the one thing to do here; it leads
  // the row in words. Only while the Calendar reminders setting is on: otherwise the setting is the first step.
  const service = reminders.data?.service ?? "";
  const setUp =
    !!reminders.data && reminders.data.enabled && isLocalServer() && service !== "running" && !changedOutside(service);
  const repair = !!reminders.data && reminders.data.enabled && isLocalServer() && changedOutside(service);
  const backgroundAction = () =>
    requestOperation({
      method: "POST",
      path: service === "paused" ? "/system/daemon/resume" : "/system/daemon/install",
      query: {},
      body: null,
      read_only: false,
      command: "",
      summary: t(service === "paused" ? "calendar.resumeSummary" : "calendar.installSummary"),
    });
  const removeWorker = () =>
    requestOperation({
      method: "POST",
      path: "/org/calendar-reminders-uninstall",
      query: { confirm: true },
      body: null,
      read_only: false,
      command: "",
      summary: t("calendar.removeSummary"),
    });
  return (
    <section aria-label={t("calendar.title")} className="flex h-full min-h-0 flex-col">
      <OperationDialog />
      <header className="flex items-center border-b border-border p-3">
        <PaneTitle
          as="h2"
          chrome={
            <PaneAction ghost icon={X} onClick={onClose}>
              {t("calendar.close")}
            </PaneAction>
          }
        >
          {t("calendar.title")}
        </PaneTitle>
      </header>
      <ReminderBand reminders={reminders} />
      {week.data?.calendars?.length && week.data.adapter ? (
        <details
          open={showCalendars}
          onToggle={(event) => setShowCalendars(event.currentTarget.open)}
          className="border-b border-border px-3 py-2 text-sm"
        >
          <summary className="cursor-pointer font-medium">
            {t("calendar.sources")} ({week.data.calendars.length})
          </summary>
          <fieldset className="pt-2">
            <legend className="sr-only">{t("calendar.sources")}</legend>
            {week.data.calendars.map((calendar) => (
              <label key={calendar.id} className="mr-4 inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={selection.adapter !== week.data?.adapter || !selection.excluded.includes(calendar.id)}
                  onChange={(event) => toggleCalendar(calendar.id, event.target.checked)}
                />
                {calendar.title}
                {calendar.primary ? t("calendar.primarySuffix") : ""}
              </label>
            ))}
          </fieldset>
        </details>
      ) : (
        !week.isPending && (
          <div className="flex flex-wrap items-center justify-between gap-x-3 border-b border-border px-3 py-1 text-sm">
            <p className="text-muted-foreground">
              {t(week.data?.calendars?.length === 0 ? "calendar.noReadableSources" : "calendar.sourcesUnavailable")}
            </p>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="pointer-coarse:min-h-11"
              onClick={() => {
                onClose();
                void navigate(`?settings=${CONNECTORS}`);
              }}
            >
              <Plug aria-hidden />
              {t(week.data?.fix ? "calendar.connect" : "calendar.connectorSettings")}
            </Button>
          </div>
        )
      )}
      {!week.isPlaceholderData && !!week.data?.warnings?.length && (
        <div role="status" className="border-b border-border px-3 py-2 text-sm">
          <p>{t("calendar.partialRead")}</p>
          <ul>
            {week.data.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      )}
      {today && data && !chosen && <TodayStatus day={today} now={now} tz={data.timezone} />}
      <div data-calendar-scroll="" className="min-h-0 flex-1 overflow-y-auto px-3 pb-3">
        {week.isPending ? (
          <p className="pt-3">{t("calendar.loading")}</p>
        ) : week.isError ? (
          <p className="pt-3">{t("calendar.unavailable")}</p>
        ) : week.data.problem ? (
          <div className="pt-3">
            <SignInProblem problem={week.data.problem} />
          </div>
        ) : chosen ? (
          <div className="pt-3">
            <EventDetail event={chosen} timezone={week.data.timezone} onBack={() => setSelected(null)} />
          </div>
        ) : (
          <>
            {!today && (
              <p className="pt-3 text-sm text-muted-foreground">
                {weekCaption(week.data.since, week.data.until, week.data.timezone)}
              </p>
            )}
            {days.length === 0 ? (
              <p className="pt-3">{t("calendar.noEventsWeek")}</p>
            ) : (
              <ol aria-label={t("calendar.agenda")}>
                {days.map((day) => (
                  <DayGroup
                    key={day.key}
                    day={day}
                    now={now}
                    tz={week.data.timezone}
                    onOpen={(event) => setSelected(eventKey(event))}
                  />
                ))}
              </ol>
            )}
          </>
        )}
      </div>
      <PaneActions className="mx-3 mb-2">
        {/* Reminders off: the setting is the first step, so it leads in words. */}
        {reminders.data && !reminders.data.enabled && (
          <PaneAction key="notifications" icon={Bell} to="?settings=notifications">
            {t("calendar.notificationSettings")}
          </PaneAction>
        )}
        {setUp && (
          <PaneAction key="background" icon={service === "paused" ? Play : BellRing} primary onClick={backgroundAction}>
            {t(service === "paused" ? "calendar.resumeBackground" : "calendar.setUpWorker")}
          </PaneAction>
        )}
        {repair && (
          <PaneAction key="doctor" icon={Stethoscope} primary to="/doctor">
            {t("calendar.openDoctor")}
          </PaneAction>
        )}
        <PaneAction key="today" icon={CalendarDays} disabled={offset === 0} onClick={() => setOffset(0)}>
          {t("calendar.today")}
        </PaneAction>
        <PaneAction key="previous" icon={ChevronLeft} disabled={offset <= -52} onClick={() => setOffset(offset - 1)}>
          {t("calendar.previousWeek")}
        </PaneAction>
        <PaneAction key="next" icon={ChevronRight} disabled={offset >= 52} onClick={() => setOffset(offset + 1)}>
          {t("calendar.nextWeek")}
        </PaneAction>
        {reminders.data && isLocalServer() && reminders.data.owner === "worker" && (
          <PaneAction key="remove" icon={Trash2} destructive onClick={removeWorker}>
            {t("calendar.removeWorker")}
          </PaneAction>
        )}
      </PaneActions>
    </section>
  );
}

/** One line, icon plus sentence, nothing to click: the fix leads the bottom row (background service or Doctor). */
function ReminderBand({ reminders }: { reminders: { data?: ReminderStatus; isPending: boolean; isError: boolean } }) {
  let line: { icon: LucideIcon; text: string } | null = null;
  if (reminders.isError) line = { icon: TriangleAlert, text: t("calendar.statusUnavailable") };
  else if (reminders.data) {
    const { enabled, service } = reminders.data;
    if (!enabled)
      line = { icon: Bell, text: t(isLocalServer() ? "calendar.turnOnInSettings" : "calendar.remindersOff") };
    else if (changedOutside(service)) {
      // The path is for the local owner only; a remote page shows the line without it (isjn).
      const unit = isLocalServer() && reminders.data.unit ? ` ${reminders.data.unit}` : "";
      line = { icon: TriangleAlert, text: t("calendar.workerChanged") + unit };
    } else if (service === "paused") line = { icon: BellOff, text: t("calendar.backgroundPaused") };
    else if (service === "not installed") {
      line = isLocalServer()
        ? { icon: BellOff, text: t("calendar.workerNeeded") }
        : { icon: BellOff, text: t("calendar.workerRemote") };
    } else if (service !== "running")
      line = { icon: TriangleAlert, text: t(isLocalServer() ? "calendar.workerRepair" : "calendar.workerUnknown") };
  }
  if (!line) return null;
  const Icon = line.icon;
  return (
    <p className="flex items-center gap-2 border-b border-border px-3 py-2 text-sm text-muted-foreground">
      <Icon className="size-4 shrink-0" aria-hidden="true" />
      {line.text}
    </p>
  );
}

/** The one polite live line, updated per minute: what is on now and what comes next. */
function TodayStatus({ day, now, tz }: { day: Day<Event>; now: number; tz: string | null }) {
  const running = day.events.find((item) => rowState(item.event, now).state === "running");
  const next = nextEvent(day.events, now);
  const nothing = t("calendar.statusNothing");
  const now_ = running
    ? t("calendar.statusLeft", {
        title: running.event.title || t("calendar.noTitle"),
        left: t("calendar.left", { span: spanText(rowState(running.event, now).minutesLeft) }),
      })
    : nothing;
  const after = next
    ? t("calendar.statusNext", {
        title: next.event.title || t("calendar.noTitle"),
        startsIn: t("calendar.startsIn", { span: spanText(rowState(next.event, now).startsIn) }),
      })
    : nothing;
  return (
    <p role="status" className="sr-only" data-time={clock(now, tz)}>
      {t("calendar.status", { now: now_, next: after })}
    </p>
  );
}

function DayGroup({
  day,
  now,
  tz,
  onOpen,
}: {
  day: Day<Event>;
  now: number;
  tz: string | null;
  onOpen: (event: Event) => void;
}) {
  const isToday = day.relation === "today";
  const id = `agenda-day-${day.key}`;
  const relation = day.relation && t(`calendar.${day.relation}`);
  const split = isToday ? nowIndex(day.events, now) : -1;
  const next = isToday ? nextEvent(day.events, now) : undefined;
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
        ref={isToday ? showToday : undefined}
        className={cn(day.tense === "past" && "text-muted-foreground")}
      >
        <h3
          id={id}
          className={cn(
            "sticky top-0 z-10 flex items-center gap-1.5 bg-background py-2 text-[13px] font-medium tracking-wide uppercase",
            isToday ? "text-foreground" : "text-muted-foreground",
          )}
        >
          {isToday && <span className="size-2 rounded-full bg-primary" aria-hidden="true" />}
          {relation ? t("calendar.dayHeader", { relation, date: day.date }) : day.date}
        </h3>
        {day.events.length === 0 ? (
          <p className="pb-2 text-sm text-muted-foreground">{t("calendar.noEventsToday")}</p>
        ) : (
          <>
            {rows(day.events.slice(0, split === -1 ? undefined : split))}
            {isToday && <NowLine now={now} tz={tz} />}
            {split !== -1 && rows(day.events.slice(split))}
          </>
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
  onOpen,
}: {
  item: DayEvent<Event>;
  tz: string | null;
  now: number;
  dim: boolean;
  next: boolean;
  onOpen: (event: Event) => void;
}) {
  const { event } = item;
  const join = conferenceLink(event.conference_url);
  const times = rowTimes(item, tz);
  const state = rowState(event, now);
  const running = state.state === "running";
  const title = event.title || t("calendar.noTitle");
  const left = t("calendar.left", { span: spanText(state.minutesLeft) });
  const startsIn = t("calendar.startsIn", { span: spanText(state.startsIn) });
  return (
    <li
      className={cn(
        "flex items-start gap-1 border-l-2 border-transparent",
        running && "border-primary",
        dim && "text-muted-foreground",
      )}
    >
      <button
        type="button"
        className="flex min-h-11 min-w-0 flex-1 gap-3 rounded-md p-2 text-left hover:bg-accent"
        onClick={() => onOpen(event)}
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
        <span className="min-w-0 flex-1">
          <span className="block font-medium break-words">{title}</span>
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
                  style={{ width: `${Math.round(state.fraction * 100)}%` }}
                />
              </span>
            </>
          )}
          {next && <span className="block text-sm text-muted-foreground">{startsIn}</span>}
        </span>
      </button>
      {join && <IconLink href={join} label={joinLabel(event.conference_url)} icon={Video} />}
    </li>
  );
}

function when(event: Event, timezone: string | null): string {
  const options: Intl.DateTimeFormatOptions = {
    dateStyle: "medium",
    timeZone: timezone ?? undefined,
  };
  if (!event.all_day) Object.assign(options, { timeStyle: "short", hourCycle: "h23" });
  const format = (date: string) => new Date(date).toLocaleString(undefined, options);
  return `${event.all_day ? `${t("calendar.allDay")} \u00b7 ` : ""}${format(event.start)}${event.all_day ? "" : ` – ${format(event.end)}`}`;
}

const personName = (person: Person) => person.name || person.email || t("calendar.nameUnavailable");

/** "Join Zoom meeting" for a known tool, else "Join meeting". */
function joinLabel(url: string | null | undefined): string {
  const provider = conferenceProvider(url);
  return provider ? t("calendar.joinProvider", { provider }) : t("calendar.join");
}

function IconLink({ href, label, icon }: { href: string; label: string; icon: LucideIcon }) {
  return (
    <PaneAction ghost icon={icon} href={href}>
      {label}
    </PaneAction>
  );
}

/** One meeting in full: provider and a Join icon button, then who organizes and who is invited. Read-only (phase 1). */
function EventDetail({ event, timezone, onBack }: { event: Event; timezone: string | null; onBack: () => void }) {
  const join = conferenceLink(event.conference_url);
  const provider = conferenceProvider(event.conference_url);
  const source = conferenceLink(event.url);
  const attendees = [...new Set((event.attendees ?? []).map(personName))];
  return (
    <article aria-label={event.title || t("calendar.noTitle")} className="space-y-3">
      <div className="flex items-start gap-1">
        <PaneAction ghost icon={ArrowLeft} onClick={onBack}>
          {t("calendar.backToWeek")}
        </PaneAction>
        <div className="min-w-0 flex-1 py-2">
          <h3 className="font-medium break-words">{event.title || t("calendar.noTitle")}</h3>
          <p className="text-muted-foreground">{when(event, timezone)}</p>
        </div>
        {join && <IconLink href={join} label={joinLabel(event.conference_url)} icon={Video} />}
        {source && <IconLink href={source} label={t("calendar.openInCalendar")} icon={ExternalLink} />}
      </div>
      <dl className="space-y-2">
        {join && <Fact term={t("calendar.provider")} value={provider ?? new URL(join).hostname} />}
        {event.location && <Fact term={t("calendar.location")} value={event.location} />}
        {event.organizer && <Fact term={t("calendar.organizer")} value={personName(event.organizer)} />}
        {event.response && <Fact term={t("calendar.yourReply")} value={t(`calendar.reply.${event.response}`)} />}
        {attendees.length > 0 && (
          <div>
            <dt className="text-muted-foreground">{t("calendar.attendees")}</dt>
            <dd>
              <ul className="space-y-1">
                {attendees.map((name) => (
                  <li key={name} className="break-words">
                    {name}
                  </li>
                ))}
              </ul>
            </dd>
          </div>
        )}
      </dl>
    </article>
  );
}

function Fact({ term, value }: { term: string; value: string }) {
  return (
    <div>
      <dt className="text-muted-foreground">{term}</dt>
      <dd className="break-words">{value}</dd>
    </div>
  );
}
