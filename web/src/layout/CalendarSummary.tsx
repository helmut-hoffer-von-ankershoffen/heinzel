// The footer calendar pane, read-only: Now, Next, Then, a Join button and Open calendar. Write actions (decline,
// extend, a running-late note) come only with a real calendar operation behind them; what the calendar does not say
// stays unsaid (no attendee count, organizer or teaser is invented).

import { useQuery } from "@tanstack/react-query";
import { ExternalLink, PanelRight, ShieldCheck, Video } from "lucide-react";
import { afresh } from "@/api/afresh";
import { readDeadline } from "@/api/deadline";
import { readInTurn } from "@/api/readTurns";
import { ReadError } from "@/api/standing";
import { token } from "@/api/token";
import { AnswerMark, lookOf } from "@/calendar/answer";
import type { Answer } from "@/calendar/meetings";
import { PaneAction } from "@/components/PaneActions";
import { t } from "@/i18n";
import { conferenceLink } from "@/lib/conferenceLink";
import { cn } from "@/lib/utils";
import { type GlyphModel, spanText } from "./calendarModel";
import { CONNECTORS } from "./settingsSections";

export type SummaryEvent = {
  id?: string;
  title: string;
  start: string;
  end: string;
  all_day?: boolean;
  conference_url?: string | null;
  location?: string | null;
  /** Where it is as one short line, from hz's one formatter (the Mac's countdown shows the same). */
  where?: string | null;
  organizer?: { name?: string | null; email?: string | null } | null;
  attendees?: unknown[] | null;
  /** My answer; none for a meeting of my own or without an invitation. */
  response?: Answer | null;
};

const LEVEL = { calm: "text-foreground", warn: "text-warn", bad: "text-bad" } as const;

type CalendarWeek = {
  events: SummaryEvent[];
  calendars?: { id: string }[] | null;
  excluded?: string[] | null;
};

/** The week the sidebar calendar reads (shared cache key); also tells which calendars are read. */
export function useCalendarWeek() {
  return useQuery({
    queryKey: ["org", "calendar", 0],
    queryFn: async ({ signal }) => {
      const url = new URL("/api/org/calendar", window.location.origin);
      url.searchParams.set("offset", "0");
      const headers = { Authorization: `Bearer ${token() ?? ""}`, ...afresh() };
      const response = await readInTurn(new Request(url, { headers, signal: readDeadline(signal) }));
      if (!response.ok) throw new ReadError(response.status, "Calendar unavailable");
      return (await response.json()) as CalendarWeek;
    },
    retry: false,
  });
}

/** "All 5 calendars" or "3 of 5 calendars"; null while the week does not say. */
export function selectionText(week: CalendarWeek | undefined): string | null {
  const all = week?.calendars;
  if (!all || all.length === 0) return null;
  const off = new Set(week.excluded ?? []);
  const read = all.filter((calendar) => !off.has(calendar.id)).length;
  if (read === all.length)
    return all.length === 1 ? t("calendar.chooser.one") : t("calendar.chooser.all", { count: all.length });
  return t("calendar.chooser.some", { read, total: all.length });
}

/** The one that is asked about and every other open one until the next meeting, the first in front. */
function openUntil(
  next: SummaryEvent | null,
  asked: SummaryEvent | null,
  active: SummaryEvent | null,
  week: SummaryEvent[],
  now: number,
): SummaryEvent[] {
  const first = asked && Date.parse(asked.end) > now ? [asked] : [];
  if (!next) return first;
  const named = new Set([asked?.id, active?.id, next.id]);
  const others = week.filter(
    (event) =>
      !event.all_day &&
      ["asked", "maybe"].includes(lookOf(event)) &&
      Date.parse(event.end) > now &&
      Date.parse(event.start) <= Date.parse(next.start) &&
      event.id !== undefined &&
      !named.has(event.id),
  );
  return [...first, ...others].sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
}

/** A few lines after the next meeting, none I declined; reads the week the sidebar calendar reads (shared cache key). */
function Then({
  after,
  asked,
  now,
  zone,
}: {
  after: SummaryEvent;
  /** They have their own lines above. */
  asked: SummaryEvent[];
  now: number;
  zone?: string | null;
}) {
  const week = useCalendarWeek();
  // After an open one that has begun, only what is still to come.
  const from = Math.max(now, Date.parse(after.start));
  const later = (week.data?.events ?? [])
    .filter(
      (event) =>
        !event.all_day &&
        lookOf(event) !== "declined" &&
        Date.parse(event.start) > from &&
        Date.parse(event.start) < now + 24 * 3_600_000 &&
        (event.id === undefined || (event.id !== after.id && asked.every(({ id }) => id !== event.id))),
    )
    .slice(0, 12);
  if (later.length === 0) return null;
  const clock = (iso: string) =>
    new Intl.DateTimeFormat(undefined, { timeStyle: "short", hourCycle: "h23", timeZone: zone ?? undefined }).format(
      new Date(iso),
    );
  return (
    <section aria-label="Then" className="space-y-1.5">
      <p className="text-[13px] font-medium tracking-wide text-muted-foreground uppercase">Then</p>
      <ul className="max-h-36 space-y-1 overflow-y-auto pr-1 text-[13px]">
        {later.map((event) => {
          const overlaps = lookOf(after) !== "declined" && Date.parse(event.start) < Date.parse(after.end);
          return (
            <li key={`${event.id ?? event.title}:${event.start}`} className="flex gap-2">
              <span className="shrink-0 tabular-nums text-muted-foreground">
                {clock(event.start)}–{clock(event.end)}
              </span>
              <span className="min-w-0 break-words">
                {event.title || "(no title)"}
                {overlaps && <span className="text-muted-foreground"> · overlaps</span>}{" "}
                <AnswerMark look={lookOf(event)} />
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Where a meeting is, one line cut to the card's width; the full location in the tooltip and for screen readers. */
function Place({ event }: { event: SummaryEvent }) {
  const line = event.where ?? event.location;
  if (!line) return null;
  const full = event.location || line;
  return (
    <p className="truncate text-[13px]" title={full}>
      <span className="sr-only">Location: {full}</span>
      <span aria-hidden="true">{line}</span>
    </p>
  );
}

function details(event: SummaryEvent): string[] {
  const count = event.attendees?.length ?? 0;
  const who = event.organizer?.name?.trim();
  return [...(who ? [`${who} organizes`] : []), ...(count > 0 ? [`${count} invited`] : [])];
}

export function CalendarSummary({
  model,
  active,
  upcoming,
  asked = null,
  unanswered = 0,
  now,
  zone,
  clock,
  heading = true,
  selection = false,
}: {
  /** False leaves out the "Calendar" title (the Mac panel draws its own header). */
  heading?: boolean;
  /** True adds the line saying how many calendars are read. */
  selection?: boolean;
  model: GlyphModel;
  active: SummaryEvent | null;
  upcoming: SummaryEvent | null;
  /** Not answered, or maybe, no later than `upcoming`. */
  asked?: SummaryEvent | null;
  /** Invitations without an answer until the end of tomorrow. */
  unanswered?: number;
  now: number;
  zone?: string | null;
  clock: (iso: string) => string;
}) {
  const level = model.kind === "meeting" || model.kind === "free" ? model.level : "calm";
  const startsIn = upcoming ? Math.max(1, Math.ceil((Date.parse(upcoming.start) - now) / 60_000)) : null;
  const week = useCalendarWeek().data;
  const chosen = selectionText(week);
  const open = openUntil(upcoming, asked, active, week?.events ?? [], now);
  // The number is said when it tells more than the lines do.
  const waiting = unanswered > open.filter((event) => lookOf(event) === "asked").length ? unanswered : 0;
  const after = upcoming ?? open[0];
  return (
    <div className="space-y-3.5 p-3 text-[14px] leading-snug">
      {heading && <p className="text-[17px] font-semibold">Calendar</p>}
      <p className="sr-only" role="status">
        {model.description}
      </p>
      <section aria-label="Now" className="space-y-1 rounded-lg bg-accent/50 p-3.5">
        <p className="text-[13px] font-medium tracking-wide text-muted-foreground uppercase">Now</p>
        {active ? (
          <>
            <p className="flex flex-wrap items-baseline justify-between gap-x-3">
              <span className="text-[17px] font-semibold break-words">In {active.title || "(no title)"}</span>
              <span className={cn("font-medium tabular-nums", LEVEL[level])}>
                {model.kind === "meeting" ? `${spanText(model.minutes)} left` : ""}
              </span>
            </p>
            <p className="text-[13px] text-muted-foreground">
              <time dateTime={active.start}>{clock(active.start)}</time>–
              <time dateTime={active.end}>{clock(active.end)}</time>
              {details(active).map((part) => ` · ${part}`)}
            </p>
            <AnswerMark look={lookOf(active)} />
            <Place event={active} />
          </>
        ) : (
          <>
            <p className="text-[17px] font-semibold">Not in a meeting</p>
            {model.kind === "free" && (
              <p className={cn("text-[13px]", LEVEL[level])}>Free for {spanText(model.minutes)}</p>
            )}
          </>
        )}
      </section>
      {(open.length > 0 || waiting > 0) && (
        <section aria-label={t("calendar.answer.legend")} className="space-y-1">
          <p className="text-[13px] font-medium tracking-wide text-muted-foreground uppercase">
            {t("calendar.answer.legend")}
          </p>
          {open.map((event) => (
            <p key={`${event.id ?? event.title}:${event.start}`} className="flex gap-2 text-[13px]">
              <span className="shrink-0 tabular-nums text-muted-foreground">
                {clock(event.start)}–{clock(event.end)}
              </span>
              <span className="min-w-0 break-words">
                {event.title || t("calendar.noTitle")} <AnswerMark look={lookOf(event)} />
              </span>
            </p>
          ))}
          {waiting > 0 && <p className="text-[13px]">{t("calendar.answer.waiting", { count: waiting })}</p>}
        </section>
      )}
      <section aria-label="Next" className="space-y-1">
        <p className="text-[13px] font-medium tracking-wide text-muted-foreground uppercase">Next</p>
        {upcoming && startsIn !== null ? (
          <>
            <p className="flex flex-wrap items-baseline justify-between gap-x-3">
              <span className="font-semibold break-words">Next: {upcoming.title || "(no title)"}</span>
              <span className="tabular-nums text-muted-foreground">in {startsIn} min</span>
            </p>
            <p className="text-[13px] text-muted-foreground">
              <time dateTime={upcoming.start}>{clock(upcoming.start)}</time>–
              <time dateTime={upcoming.end}>{clock(upcoming.end)}</time>
              {details(upcoming).map((part) => ` · ${part}`)}
            </p>
            <AnswerMark look={lookOf(upcoming)} />
            <Place event={upcoming} />
          </>
        ) : (
          <p>None through tomorrow</p>
        )}
      </section>
      {after && <Then after={after} asked={open} now={now} zone={zone} />}
      {selection && chosen && <p className="text-[13px] text-muted-foreground">{chosen}</p>}
    </div>
  );
}

/**
 * The calendar write actions this build has (Decline, Extend, running late). None yet: a permission is asked only
 * where a feature needs it, so the pane asks for calendar permissions only once one exists.
 */
export const CALENDAR_WRITE_ACTIONS: readonly string[] = [];

/**
 * The pane's one action row: Join (when the meeting has a link), Open calendar, which closes the pane it sits in,
 * and the consent link when this build has a calendar write action and the connector is read-only. No calendar
 * write operation exists yet, so no Decline, Extend or running-late button: a button that does nothing is never drawn.
 */
export function calendarActions({
  active,
  upcoming,
  onOpen,
  full,
  writable,
  writeActions = CALENDAR_WRITE_ACTIONS,
  link = null,
}: {
  /** The meeting's own page in the calendar's web app ("Open in Google Calendar"); null leaves the action out. */
  link?: { label: string; url: string } | null;
  active: SummaryEvent | null;
  upcoming: SummaryEvent | null;
  onOpen: () => void;
  full: boolean;
  /** From `hz org agenda`: true when the connector declares write, false when read-only, null when unknown. */
  writable?: boolean | null;
  writeActions?: readonly string[];
}) {
  const meeting = active ?? upcoming;
  const join = full ? conferenceLink(meeting?.conference_url) : null;
  const title = meeting?.title ?? "";
  return (
    <>
      {join && (
        <PaneAction key="join" icon={Video} href={join}>
          {`Join ${title}`}
        </PaneAction>
      )}
      <PaneAction key="open" icon={PanelRight} onClick={onOpen} leaves>
        Open calendar
      </PaneAction>
      {link && (
        <PaneAction key="web" icon={ExternalLink} href={link.url}>
          {t("calendar.card.openIn", { label: link.label })}
        </PaneAction>
      )}
      {full && writeActions.length > 0 && writable === false && (
        <PaneAction key="allow" icon={ShieldCheck} to={`?settings=${CONNECTORS}&calendarIntent=write`}>
          {t("calendar.writeAction")}
        </PaneAction>
      )}
    </>
  );
}
