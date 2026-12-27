// What all your Heinzels do by themselves in the next seven days (`/heinzel/week`): by day and time, who does it and
// what, the paused ones marked where they would come. A press leads to that job on its Heinzel's page; nothing is
// changed here. Of those that keep to a file or live in another workspace hz knows no times for the whole week: they
// stand below with what is known of them. What waits for something, such as rain, has no time either: it stands below
// the days with what it waits for.
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useId } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useHeinzelmaennchen, useHeinzelSessions } from "@/api/queries";
import type { components } from "@/api/schema";
import { Loaded, Page } from "@/components/common";
import { ActivityFace } from "@/heinzel/ActivityFace";
import { useReadAfterTurns, useTurnMarks } from "@/heinzel/afterTurns";
import { FileRow, Row } from "@/heinzel/HeinzelList";
import { NeighbourRow } from "@/heinzel/NeighbourRow";
import { OPEN } from "@/heinzel/page/Timetable";
import { t } from "@/i18n";
import { addDays, dayKey } from "@/layout/agendaModel";
import { dayHeading } from "@/lib/dayTime";
import { cn } from "@/lib/utils";
import { zoneTime } from "@/lib/zoneTime";
import { useNeighbours } from "@/workspaces/workspaces";

type ComingDays = components["schemas"]["ComingDays"];
type Coming = NonNullable<ComingDays["rows"]>[number];

const DAYS = 7;
const AGAIN_MS = 60_000;
const FACE = "size-10 shrink-0 overflow-hidden";
const LIST = "divide-y divide-border rounded-xl border border-border bg-card";

/** Where a row of the week leads: that job, open on its Heinzel's page. */
const jobPath = ({ session_id, id }: Pick<Coming, "session_id" | "id">) =>
  `/heinzel/${session_id}?${OPEN}=${encodeURIComponent(id)}`;

function dayWords(day: string, today: string): string {
  if (day === addDays(today, 1)) return t("week.tomorrow");
  return dayHeading(`${day}T12:00:00Z`, new Date(`${today}T12:00:00Z`), "UTC");
}

function ComingRow({ row, zone, face }: { row: Coming; zone: string; face: ReactNode }) {
  const at = (iso: string) => zoneTime(new Date(iso), zone);
  const still = row.state !== "on";
  const notes = [
    row.name,
    ...(row.times > 1 ? [t("week.times", { count: row.times, last: at(row.last) })] : []),
    ...(still ? [t(row.state === "paused" ? "week.paused" : "week.waits")] : []),
  ];
  return (
    <Row
      to={jobPath(row)}
      face={
        <>
          <time dateTime={row.first} className={cn("w-12 shrink-0 font-medium tabular-nums", still && "line-through")}>
            {at(row.first)}
          </time>{" "}
          {face}
        </>
      }
      name={row.title}
      line={notes.join(" · ")}
    />
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  const heading = useId();
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-2">
      <h2 id={heading} className="text-base font-semibold">
        {title}
      </h2>
      <ul className={LIST}>{children}</ul>
    </section>
  );
}

function Days({ coming }: { coming: ComingDays }) {
  const sessions = useHeinzelSessions().data?.sessions ?? [];
  const files = (useHeinzelmaennchen().data?.heinzelmaennchen ?? []).filter(({ next_run }) => next_run);
  const elsewhere = (useNeighbours().data ?? []).filter(({ jobs }) => jobs.length > 0);
  const all = coming.rows ?? [];
  const rows = all.filter(({ standing }) => !standing);
  const watching = coming.watching ?? [];
  const faceOf = (id: string) => (
    <ActivityFace appearance={sessions.find((one) => one.session_id === id)?.appearance} className={FACE} />
  );
  const days = new Map<string, Coming[]>();
  for (const row of rows) days.set(row.day, [...(days.get(row.day) ?? []), row]);
  const today = dayKey(new Date(), coming.zone);
  return (
    <>
      {!coming.service && rows.length + watching.length > 0 && (
        <p className="rounded-lg border border-warn p-3 text-sm">{t("week.service")}</p>
      )}
      {rows.length + watching.length === 0 && <p className="text-sm sm:text-base">{t("week.nothing")}</p>}
      {[...days].map(([day, its]) => (
        <Section key={day} title={dayWords(day, today)}>
          {its.map((row) => (
            <ComingRow
              key={`${row.session_id} ${row.id} ${row.first}`}
              row={row}
              zone={coming.zone}
              face={faceOf(row.session_id)}
            />
          ))}
        </Section>
      ))}
      {watching.length > 0 && (
        <Section title={t("week.watching")}>
          {watching.map((one) => (
            <Row
              key={`${one.session_id} ${one.id}`}
              to={jobPath(one)}
              face={faceOf(one.session_id)}
              name={one.title}
              line={[one.name, one.when, ...(one.paused ? [t("week.paused")] : [])].join(" · ")}
            />
          ))}
        </Section>
      )}
      {files.length + elsewhere.length > 0 && (
        <Section title={t("week.others")}>
          {files.map((one) => (
            <FileRow key={`${one.namespace}:${one.name}`} one={one} zone={coming.zone} />
          ))}
          {elsewhere.map((one) => (
            <NeighbourRow
              key={`${one.connection}:${one.id}`}
              one={one}
              face={FACE}
              says={[
                t("workspaces.livesOn", { name: one.workspace }),
                ...one.jobs.map(({ title, runs }) => `${title}, ${runs}`),
              ].join(" · ")}
            />
          ))}
        </Section>
      )}
      {all.length > rows.length && <p className="text-sm text-muted-foreground">{t("week.nights")}</p>}
    </>
  );
}

export function Week() {
  // Said in the chat beside it, “forget that” is gone from here with the answer.
  useReadAfterTurns(useTurnMarks(), [{ queryKey: keys.heinzel.coming(DAYS) }]);
  const coming = useQuery({
    queryKey: keys.heinzel.coming(DAYS),
    queryFn: () => unwrap(api.GET("/heinzel/coming", { params: { query: { days: DAYS } } })),
    staleTime: 0,
    refetchInterval: ({ state }) => (state.error ? false : AGAIN_MS),
  });
  return (
    <Page title={t("week.title")} intro={t("week.intro")}>
      <Loaded query={coming}>{(found) => <Days coming={found} />}</Loaded>
    </Page>
  );
}
