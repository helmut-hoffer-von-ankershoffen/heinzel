// The calendar pane's content and its state, shared by the footer's calendar item and the Mac menu bar panel, so
// both read the same agenda query and draw the same Now, Next and Then. Only where it sits differs.

import { useEffect, useMemo } from "react";
import { standing } from "@/api/standing";
import { AsOf } from "@/calendar/AsOf";
import { MeetingCards } from "@/calendar/MeetingCards";
import { t } from "@/i18n";
import { zoneTime } from "@/lib/zoneTime";
import { useAgenda } from "./agenda";
import { CalendarSummary, type SummaryEvent } from "./CalendarSummary";
import { type AgendaData, type GlyphModel, glyphModel } from "./calendarModel";
import { isExpiredSignIn, SignInProblem } from "./SignInProblem";

type Meeting = AgendaData["current"] & object;
/** A meeting with its place line from hz's formatter. */
type Placed = Meeting & SummaryEvent;

export type CalendarPaneState = {
  agenda: ReturnType<typeof useAgenda>;
  model: GlyphModel;
  active: SummaryEvent | null;
  upcoming: SummaryEvent | null;
  /** Not answered, or maybe, no later than the next one. */
  asked: SummaryEvent | null;
  zone: string | null | undefined;
  /** True when the pane has the summary (not loading, failed or waiting for a sign-in). */
  full: boolean;
  /** Since when it is not fresh, in milliseconds; null while it is. */
  since: number | null;
  /** The meetings are fresh: one can be joined from here. */
  act: boolean;
};

/** The agenda at `now`, refetched once a meeting ends or the next one starts. */
export function useCalendarPane(now: number): CalendarPaneState {
  const agenda = useAgenda();
  const boundary = [agenda.data?.current?.end, agenda.data?.next?.start]
    .filter((value): value is string => Boolean(value))
    .map(Date.parse)
    .filter((value) => value > agenda.dataUpdatedAt && value <= now);
  useEffect(() => {
    if (boundary.length) void agenda.refetch();
  }, [agenda.refetch, boundary.length]);
  const { shown, act, since } = standing(agenda);
  const failed = !agenda.isPending && !shown;
  const model = glyphModel({ agenda: agenda.data, failed, pending: agenda.isPending, now });
  // Each meeting with its place line, built once per read so a render keeps the same objects.
  const placed = useMemo(() => {
    const data = agenda.data;
    const placeOf = (event: Meeting | null | undefined, where: string | null | undefined): Placed | null =>
      event ? { ...event, where } : null;
    return { current: placeOf(data?.current, data?.current_where), next: placeOf(data?.next, data?.next_where) };
  }, [agenda.data]);
  const events = [placed.current, placed.next].filter((e): e is Placed => Boolean(e));
  const active =
    events
      .filter((e) => Date.parse(e.start) <= now && now < Date.parse(e.end))
      .sort((a, b) => Date.parse(b.start) - Date.parse(a.start))[0] ?? null;
  const next = placed.next;
  const upcoming = next && Date.parse(next.start) > now ? next : null;
  const full = shown && !agenda.data?.problem;
  const asked = agenda.data?.asked ?? null;
  return { agenda, model, active, upcoming, asked, zone: agenda.data?.timezone, full, since, act };
}

/** Loading, unavailable, a connector sign-in, or the summary itself. */
export function CalendarPaneBody({
  pane,
  now,
  heading = true,
  selection = false,
}: {
  pane: CalendarPaneState;
  now: number;
  heading?: boolean;
  selection?: boolean;
}) {
  const { agenda, model, active, upcoming, asked, zone } = pane;
  if (agenda.isPending) return <p className="p-3">Loading calendar…</p>;
  if (!standing(agenda).shown) return <p className="p-3">{t("calendar.unavailable")}</p>;
  if (agenda.data?.problem)
    return (
      <div className="space-y-2 p-3">
        {heading && <p className="text-[17px] font-semibold">Calendar</p>}
        <SignInProblem problem={agenda.data.problem} />
      </div>
    );
  return (
    <>
      <AsOf since={pane.since} zone={zone ?? null} className="px-3 pt-3" />
      <CalendarSummary
        model={model}
        active={active}
        upcoming={upcoming}
        asked={asked}
        unanswered={agenda.data?.unanswered}
        now={now}
        heading={heading}
        selection={selection}
        zone={zone}
        clock={(iso) => zoneTime(new Date(iso), zone ?? undefined)}
      />
    </>
  );
}

/** The footer pane's body: the same compact meeting cards every surface draws; the agenda's own states lead while it loads or fails. */
export function CalendarFooterBody({ pane, now }: { pane: CalendarPaneState; now: number }) {
  // The popover floats over the screen: for a sign-in it only points at the calendar, which holds the one fix.
  if (isExpiredSignIn(pane.agenda.data?.problem)) return <p className="p-3">{t("calendar.signInExpiredShort")}</p>;
  if (!pane.full || !pane.act) return <CalendarPaneBody pane={pane} now={now} />;
  return (
    <div className="p-3">
      <MeetingCards variant="compact" />
    </div>
  );
}
