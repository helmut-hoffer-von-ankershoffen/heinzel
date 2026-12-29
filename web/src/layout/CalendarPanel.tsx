// The app's calendar sidebar (design v3, section 7): the same meeting cards the menu bar window draws, a countdown strip,
// Today or Week with paging, the calendar chooser and the reminders at the foot. On a
// phone the first card's main actions repeat in a bar above the home indicator.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell,
  BellOff,
  BellRing,
  CalendarClock,
  ChevronDown,
  ChevronRight,
  type LucideIcon,
  Play,
  Plug,
  Stethoscope,
  Trash2,
  TriangleAlert,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { requestMenuAction } from "@/about/menu";
import { afresh } from "@/api/afresh";
import { readDeadline } from "@/api/deadline";
import { keys } from "@/api/keys";
import { readInTurn } from "@/api/readTurns";
import { ReadError, standing } from "@/api/standing";
import { stream } from "@/api/stream";
import { token } from "@/api/token";
import { AsOf } from "@/calendar/AsOf";
import { lookOf, settled } from "@/calendar/answer";
import { CountdownStrip } from "@/calendar/CountdownStrip";
import { CalendarLink, DayWeek, type Event, eventKey, useView, useWeek } from "@/calendar/DayWeek";
import { EventDetail, useEventDetail } from "@/calendar/EventDetail";
import { MeetingCards, MeetingProvider, PhoneActionBar, useMeetingContext } from "@/calendar/MeetingCards";
import { httpsOnly, notConnected } from "@/calendar/meetings";
import { OperationDialog } from "@/components/OperationDialog";
import { PaneAction, PaneActions, PaneTitle } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { NavRow } from "@/components/ui/nav-row";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
import { requestOperation } from "@/lib/operationRun";
import { cn } from "@/lib/utils";
import { useKeyboardOpen } from "@/lib/viewport";
import { clock, groupWeek, nextEvent, rowState } from "./agendaModel";
import { selectionText } from "./CalendarSummary";
import { spanText } from "./calendarModel";
import { isExpiredSignIn, SignInProblem } from "./SignInProblem";
import { CONNECTORS } from "./settingsSections";

/** Who delivers reminders: the background service (owner daemon) or the separate worker of older installs. */
type ReminderStatus = { enabled: boolean; service: string; owner?: string | null; unit?: string | null };
/** The separate reminder service was changed outside Heinzel: Heinzel leaves it alone, Doctor says what to do. */
const changedOutside = (service: string) => service === "changed" || service === "unverified";

export function CalendarPanel({ onClose }: { onClose: () => void }) {
  return (
    <MeetingProvider>
      <Panel onClose={onClose} />
    </MeetingProvider>
  );
}

function Panel({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const [offset, setOffset] = useState(0);
  const [view, setView] = useView();
  const queries = useQueryClient();
  const [showCalendars, setShowCalendars] = useState(false);
  const state = useMeetingContext();
  const now = state?.now ?? Date.now();
  const week = useWeek(offset);
  const detail = useEventDetail<Event>(standing(week).shown);
  const excluded = week.data?.excluded ?? [];
  const toggleCalendar = async (id: string, checked: boolean) => {
    const { adapter, calendars } = week.data ?? {};
    if (!adapter || !calendars) return;
    const previous = new Set(excluded);
    const next = calendars.flatMap((calendar) =>
      (calendar.id === id ? !checked : previous.has(calendar.id)) ? [calendar.id] : [],
    );
    detail.close();
    try {
      await stream("/org/calendar-choose", {}, () => {}, undefined, { adapter, excluded: next });
    } catch {
      /* The server keeps the old choice; the refetch below shows it. */
    }
    // The footer, the menu bar panel, the Today widgets and this pane read the one server-side choice.
    await queries.invalidateQueries({ queryKey: keys.org.all });
  };
  const reminders = useQuery({
    queryKey: keys.org.reminders,
    queryFn: async ({ signal }): Promise<ReminderStatus> => {
      const url = new URL("/api/org/calendar-reminders-status", window.location.origin);
      const headers = { Authorization: `Bearer ${token() ?? ""}`, ...afresh() };
      const response = await readInTurn(new Request(url, { headers, signal: readDeadline(signal) }));
      if (!response.ok) throw new ReadError(response.status, t("calendar.reminderStatusFailed"));
      return (await response.json()) as ReminderStatus;
    },
    refetchInterval: 60_000,
    retry: false,
  });
  // An expired sign-in explains the missing calendar choices and reminders: one message below says it, not three.
  const signedOut = isExpiredSignIn(week.data?.problem);
  // Without a calendar there is nothing to choose and nothing to be reminded of: one sentence and one button say it.
  const unconnected = notConnected(week.data?.problem);
  const connect = () => {
    onClose();
    void navigate(`?settings=${CONNECTORS}`);
  };
  const data = week.data && !week.data.problem ? week.data : undefined;
  const days = data
    ? groupWeek({ events: data.events, since: data.since, until: data.until, now, tz: data.timezone })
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
      show_command: true,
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
      show_command: true,
      command: "",
      summary: t("calendar.removeSummary"),
    });
  // The cards and the days are two reads; the older one that is not fresh speaks for both.
  const { since } = standing(
    ...[week, state?.query].filter((read) => read?.data !== undefined).map((read) => read ?? {}),
  );
  const offline = since !== null;
  // A phone in landscape: the notices, the events and the actions don't fit one above the other, so they scroll together
  // under the title. The largest iPhones are 440 px high then.
  // A short screen, or one the keyboard made short: the whole panel scrolls as one, so that no action ends outside it.
  const keyboard = useKeyboardOpen();
  const short = useMediaQuery("(max-height: 480px)") || keyboard;
  const fallbackLink = httpsOnly(state?.cards?.web_today);
  // The field being typed in (the place of a day) stays in the part the keyboard leaves, at each letter.
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    const area = panel.current;
    if (!keyboard || !area) return;
    const keep = (event: { target: EventTarget | null }) => {
      if (event.target instanceof HTMLElement && event.target.matches("input, textarea, select"))
        event.target.scrollIntoView?.({ block: "nearest" });
    };
    for (const type of ["focusin", "input"]) area.addEventListener(type, keep);
    return () => {
      for (const type of ["focusin", "input"]) area.removeEventListener(type, keep);
    };
  }, [keyboard]);
  return (
    <section ref={panel} aria-label={t("calendar.title")} className="relative flex h-full min-h-0 flex-col">
      <OperationDialog />
      <header className={cn("flex items-center border-b border-border", short ? "px-3 py-1" : "p-3")}>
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
      <div
        data-calendar-scroll={short ? "" : undefined}
        className={cn("min-h-0 flex-1", short ? "overflow-y-auto" : "flex flex-col")}
      >
        {!signedOut && !unconnected && (
          <div className="flex flex-wrap items-center justify-between gap-x-2 border-b border-border px-3 py-1">
            {week.data?.calendars?.length && week.data.adapter ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                aria-expanded={showCalendars}
                aria-controls="calendar-chooser"
                className="pointer-coarse:min-h-11"
                onClick={() => setShowCalendars(!showCalendars)}
              >
                {selectionText(week.data) ?? t("calendar.sources")}
                <ChevronDown aria-hidden="true" />
              </Button>
            ) : (
              !week.isPending &&
              !signedOut && (
                <>
                  <p className="text-sm text-muted-foreground">
                    {/* A connector that can't list calendars says what is read, not a bare "unavailable" (k5azd). */}
                    {week.data?.sources_note ??
                      t(
                        week.data?.calendars?.length === 0
                          ? "calendar.noReadableSources"
                          : "calendar.sourcesUnavailable",
                      )}
                  </p>
                  {week.data?.sources_note && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="pointer-coarse:min-h-11"
                      onClick={() => requestMenuAction("updates")}
                    >
                      {t("updates.check")}
                    </Button>
                  )}
                  <Button type="button" variant="ghost" size="sm" className="pointer-coarse:min-h-11" onClick={connect}>
                    <Plug aria-hidden />
                    {t(week.data?.fix ? "calendar.connect" : "calendar.connectorSettings")}
                  </Button>
                </>
              )
            )}
            <CalendarLink
              week={week.data}
              view={view}
              offset={offset}
              fallback={fallbackLink ? { label: state?.cards?.web_label, url: fallbackLink } : null}
            />
          </div>
        )}
        {showCalendars && week.data?.calendars?.length && week.data.adapter && (
          <fieldset id="calendar-chooser" className="border-b border-border px-3 py-2 text-sm">
            <legend className="sr-only">{t("calendar.sources")}</legend>
            {week.data.calendars.map((calendar) => (
              <label key={calendar.id} className="mr-4 inline-flex min-h-8 items-center gap-2 pointer-coarse:min-h-11">
                <input
                  type="checkbox"
                  disabled={offline}
                  checked={!excluded.includes(calendar.id)}
                  onChange={(event) => void toggleCalendar(calendar.id, event.target.checked)}
                />
                {calendar.title}
                {calendar.primary ? t("calendar.primarySuffix") : ""}
              </label>
            ))}
          </fieldset>
        )}
        {!signedOut && !unconnected && <ReminderBand reminders={reminders} />}
        <AsOf since={since} zone={week.data?.timezone ?? null} className="border-b border-border px-3 py-2" />
        {!week.isPlaceholderData && !!week.data?.warnings?.length && (
          <div role="status" className="border-b border-border px-3 py-2 text-sm">
            <p>{t("calendar.partialRead")}</p>
            <ul>
              {week.data.warnings.map((warning) => (
                <li key={warning}>
                  {/* One calendar of several whose sign-in expired: its connector's Sign in, by the name it gives (79dm). */}
                  <SignInProblem problem={warning} capability={null} />
                </li>
              ))}
            </ul>
          </div>
        )}
        {state && <CountdownStrip state={state} />}
        {today && data && <TodayStatus day={today} now={now} tz={data.timezone} />}
        {/* No padding on the scroller itself: a sticky day header sticks to its top edge, so top padding would leave a
          strip above the header where the rows scrolling up show through. The bottom fades over its own padding. */}
        <div
          data-calendar-scroll={short ? undefined : ""}
          className={cn(
            "px-3 pb-3",
            !short &&
              "min-h-0 overflow-y-auto [mask-image:linear-gradient(to_bottom,black_calc(100%-0.75rem),transparent)]",
            // One sentence needs no height of its own: the button that answers it stands right below, not at the far end.
            !short && !unconnected && "flex-1",
          )}
        >
          <div className="space-y-3 pt-3">
            {week.isPending ? (
              <p>{t("calendar.loading")}</p>
            ) : !standing(week).shown ? (
              <p>{t("calendar.unavailable")}</p>
            ) : unconnected ? (
              <p>{week.data?.problem}</p>
            ) : week.data?.problem ? (
              <SignInProblem problem={week.data.problem} />
            ) : (
              <>
                <MeetingCards variant="sidebar" />
                <DayWeek
                  week={week}
                  offset={offset}
                  setOffset={(next) => {
                    detail.close();
                    setOffset(next);
                  }}
                  now={now}
                  view={view}
                  setView={setView}
                  paging
                  disabled={offline}
                  selected={detail.event ? eventKey(detail.event) : null}
                  onSelect={detail.open}
                />
                {/* Not among the reminders' actions: the first of those is the next step. */}
                <NavRow onClick={() => navigate("/heinzel/week")}>
                  <CalendarClock aria-hidden className="size-4 text-icon" />
                  <span className="min-w-0 flex-1">{t("calendar.heinzels")}</span>
                  <ChevronRight aria-hidden className="size-4 text-icon" />
                </NavRow>
              </>
            )}
          </div>
        </div>
        {state && <PhoneActionBar state={state} />}
        <PaneActions className="mx-3 mb-2">
          {unconnected && (
            <PaneAction key="connect" icon={Plug} onClick={connect}>
              {t("calendar.connect")}
            </PaneAction>
          )}
          {/* Reminders off: the setting is the first step, so it leads in words. */}
          {reminders.data && !reminders.data.enabled && !unconnected && (
            <PaneAction key="notifications" icon={Bell} to="?settings=notifications">
              {t("calendar.notificationSettings")}
            </PaneAction>
          )}
          {setUp && !unconnected && (
            <PaneAction key="background" icon={service === "paused" ? Play : BellRing} onClick={backgroundAction}>
              {t(service === "paused" ? "calendar.resumeBackground" : "calendar.setUpWorker")}
            </PaneAction>
          )}
          {repair && (
            <PaneAction key="doctor" icon={Stethoscope} to="/doctor">
              {t("calendar.openDoctor")}
            </PaneAction>
          )}
          {reminders.data && isLocalServer() && reminders.data.owner === "worker" && (
            <PaneAction key="remove" icon={Trash2} destructive onClick={removeWorker}>
              {t("calendar.removeWorker")}
            </PaneAction>
          )}
        </PaneActions>
      </div>
      {detail.event && (
        <EventDetail
          event={detail.event}
          zone={data?.timezone ?? null}
          webLabel={data?.web?.label ?? state?.cards?.web_label}
          answerable={!!data?.answerable}
          since={since}
          onAnswered={detail.replace}
          onClose={detail.close}
        />
      )}
    </section>
  );
}

function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => window.matchMedia?.(query).matches ?? false);
  useEffect(() => {
    const list = window.matchMedia?.(query);
    if (!list) return;
    const update = () => setMatches(list.matches);
    list.addEventListener("change", update);
    return () => list.removeEventListener("change", update);
  }, [query]);
  return matches;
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
function TodayStatus({
  day,
  now,
  tz,
}: {
  day: ReturnType<typeof groupWeek<Event>>[number];
  now: number;
  tz: string | null;
}) {
  const runs = day.events.filter((item) => rowState(item.event, now).state === "running");
  // As the footer and the cards say it: a plan of mine first, else one I said maybe to, with that word.
  const maybe = runs.find((item) => lookOf(item.event) === "maybe");
  const running = runs.find((item) => settled(item.event)) ?? maybe;
  const next = nextEvent(day.events, now, settled);
  const nothing = t("calendar.statusNothing");
  const now_ = running
    ? t("calendar.statusLeft", {
        title:
          running === maybe
            ? t("calendar.maybeTitle", { title: running.event.title || t("calendar.noTitle") })
            : running.event.title || t("calendar.noTitle"),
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
