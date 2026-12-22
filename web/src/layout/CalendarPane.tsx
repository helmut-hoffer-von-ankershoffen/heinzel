// The calendar pane's content and its state, shared by the footer's calendar item and the Mac menu bar panel, so
// both read the same agenda query and draw the same Now, Next and Then. Only where it sits differs.

import { useEffect, useMemo } from "react";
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
  zone: string | null | undefined;
  /** True when the pane has the summary (not loading, failed or waiting for a sign-in). */
  full: boolean;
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
  // One failed refresh keeps the last agenda (it says since when); only one that never answered is unavailable.
  const failed = agenda.isError && !agenda.data;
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
  const full = !agenda.isPending && !failed && !agenda.data?.problem;
  return { agenda, model, active, upcoming, zone: agenda.data?.timezone, full };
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
  const { agenda, model, active, upcoming, zone } = pane;
  if (agenda.isPending) return <p className="p-3">Loading calendar…</p>;
  if (agenda.isError && !agenda.data) return <p className="p-3">{t("calendar.unavailable")}</p>;
  if (agenda.data?.problem)
    return (
      <div className="space-y-2 p-3">
        {heading && <p className="text-[17px] font-semibold">Calendar</p>}
        <SignInProblem problem={agenda.data.problem} />
      </div>
    );
  return (
    <>
      <OfflineLine pane={pane} />
      <CalendarSummary
        model={model}
        active={active}
        upcoming={upcoming}
        now={now}
        heading={heading}
        selection={selection}
        zone={zone}
        clock={(iso) => zoneTime(new Date(iso), zone ?? undefined)}
      />
    </>
  );
}

/** Above what was read last, while the latest refresh failed: since when it is not fresh. */
function OfflineLine({ pane: { agenda, zone } }: { pane: CalendarPaneState }) {
  if (!agenda.isError || !agenda.data) return null;
  return (
    <p role="status" className="px-3 pt-3 text-sm text-muted-foreground">
      {t("calendar.offline.asOf", { time: zoneTime(new Date(agenda.dataUpdatedAt), zone ?? undefined) })}
    </p>
  );
}

/** The footer pane's body: the same compact meeting cards every surface draws; the agenda's own states lead while it loads or fails. */
export function CalendarFooterBody({ pane, now }: { pane: CalendarPaneState; now: number }) {
  // The popover floats over the screen: for a sign-in it only points at the calendar, which holds the one fix.
  if (isExpiredSignIn(pane.agenda.data?.problem)) return <p className="p-3">{t("calendar.signInExpiredShort")}</p>;
  if (!pane.full) return <CalendarPaneBody pane={pane} now={now} />;
  return (
    <>
      <OfflineLine pane={pane} />
      <div className="p-3">
        <MeetingCards variant="compact" />
      </div>
    </>
  );
}
