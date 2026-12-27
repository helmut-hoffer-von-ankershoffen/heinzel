// Your Heinzels, each with its picture, its name and what it does next; a press opens its page. Those that keep to a
// file of yours or your team's stand in the same list and open that file's page, and those of your other workspaces too.
import { type UseQueryResult, useQueries } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { type ReactNode, useId } from "react";
import { Link } from "react-router";
import type { SchemaHeinzelSummary, SchemaSessionSummary } from "@/api/client";
import { t } from "@/i18n";
import { useCalendarZone } from "@/layout/agenda";
import { contractPath } from "@/layout/navigation";
import { useNeighbours } from "@/workspaces/workspaces";
import { ActivityFace } from "./ActivityFace";
import { type Activity, sessionWord } from "./activity";
import { readJobs } from "./jobs/queries";
import type { HeinzelJobs } from "./jobs/types";
import { momentWords } from "./jobs/when";
import { knownMood, moodWord, tellsMood } from "./mood";
import { NeighbourRow } from "./NeighbourRow";
import { type OwnTimes, readOwn } from "./own/queries";
import { comings } from "./own/WhenItComes";

/** States that say something of now; the others say only that nothing happens, which its next run says better. */
const TELLING: readonly (Activity | undefined)[] = ["stuck", "waiting_for_you", "overloaded", "working"];

const next = (iso: string, zone: string | undefined) => t("heinzels.next", { when: momentWords(iso, zone) });

/** Its times by itself as its own page lists them; what every Heinzel does at night isn't worth the line. */
const asked = (jobs: HeinzelJobs, own: OwnTimes | undefined) =>
  comings(jobs.jobs, own?.entries ?? [], jobs.zone).filter(({ standing }) => !standing);

/** What it does next, or why it does nothing by itself. */
function planned(jobs: HeinzelJobs, own: OwnTimes | undefined): string {
  const [first] = asked(jobs, own);
  if (!first) return t("heinzels.noJob");
  const paused = [
    ...jobs.jobs.map(({ state }) => state),
    ...(own?.entries ?? []).filter(({ standing }) => !standing).map(({ state }) => state),
  ].every((state) => state === "paused");
  if (paused) return t("jobs.state.paused");
  return first.next && jobs.service && !jobs.problem ? next(first.next, jobs.zone) : t("heinzels.alone");
}

function sessionLine(session: SchemaSessionSummary, jobs: HeinzelJobs | undefined, own: OwnTimes | undefined): string {
  if (session.state === "retired" || !jobs) return sessionWord(session);
  const idle = asked(jobs, own).length === 0;
  // Its own times could not be read, so nobody can say that it has nothing to do.
  if (idle && !own) return sessionWord(session);
  // One that works by older terms has its times elsewhere: its state is what is known here.
  if (idle && session.contract_version) return sessionWord(session);
  // How it is comes first where the face says something; what a face at rest says is only read aloud (`Row`).
  const mood = knownMood(session.mood);
  const plan = [...(mood && tellsMood(mood) ? [moodWord(mood)] : []), planned(jobs, own)].join(" · ");
  if (!TELLING.includes(session.activity)) return plan;
  return idle ? sessionWord(session) : `${sessionWord(session)} · ${plan}`;
}

/** The mood of a face that says nothing special, for whoever does not see it; nothing when the line says it. */
function quietMood(session: SchemaSessionSummary): string | undefined {
  const mood = knownMood(session.mood);
  return mood && !tellsMood(mood) ? moodWord(mood) : undefined;
}

function fileLine(one: SchemaHeinzelSummary, zone: string | undefined): string {
  const plan = one.quarantine
    ? t("heinzels.stopped", { why: one.quarantine })
    : one.state === "blocked" || one.state === "broken"
      ? t(`heinzels.${one.state}`)
      : one.next_run
        ? next(one.next_run, zone)
        : t("heinzels.byHand");
  return [
    ...(one.namespace === "team" ? [t("heinzels.team")] : []),
    plan,
    ...(one.drafts > 0 ? [one.drafts === 1 ? t("heinzels.draft") : t("heinzels.drafts", { count: one.drafts })] : []),
  ].join(" · ");
}

type RowProps = { to: string; face: ReactNode; name: string; line: string; heard?: string };

/** `face`: what stands before the words, in the week with its time. */
export function Row({ to, face, name, line, heard }: RowProps) {
  return (
    <li>
      <Link
        to={to}
        data-nav-row
        className="flex min-h-14 min-w-0 items-center gap-3 rounded-lg px-3 py-2 hover:bg-accent/60"
      >
        {face}
        <span className="min-w-0 flex-1">
          <span className="block font-medium [overflow-wrap:anywhere]">{name}</span>{" "}
          <span className="block text-sm text-muted-foreground [overflow-wrap:anywhere]">
            {heard && <span className="sr-only">{heard}. </span>}
            {line}
          </span>
        </span>
        <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      </Link>
    </li>
  );
}

const FACE = "size-12 shrink-0 overflow-hidden";

/** One that keeps to a file; it opens that file's page. */
export const FileRow = ({ one, zone }: { one: SchemaHeinzelSummary; zone: string | undefined }) => (
  <Row
    to={contractPath(`${one.namespace}:${one.name}`)}
    face={<ActivityFace appearance={undefined} className={FACE} />}
    name={one.title ?? one.name}
    line={fileLine(one, zone)}
  />
);

export function HeinzelList({ sessions, files }: { sessions: SchemaSessionSummary[]; files: SchemaHeinzelSummary[] }) {
  const heading = useId();
  const zone = useCalendarZone();
  // Newest first as hz lists them; the retired ones, which do nothing more, come last.
  const active = sessions.filter(({ state }) => state !== "retired");
  const retired = sessions.filter(({ state }) => state === "retired");
  const jobs = useQueries({ queries: active.map(({ session_id: id }) => readJobs(id)) });
  const own = useQueries({ queries: active.map(({ session_id: id }) => readOwn(id)) });
  const elsewhere = useNeighbours().data ?? [];
  if (sessions.length + files.length + elsewhere.length === 0) return null;
  const row = (session: SchemaSessionSummary, jobs?: UseQueryResult<HeinzelJobs>, own?: UseQueryResult<OwnTimes>) => (
    <Row
      key={session.session_id}
      to={`/heinzel/${session.session_id}`}
      face={
        <ActivityFace
          appearance={session.appearance}
          activity={session.activity}
          mood={session.mood}
          className={FACE}
        />
      }
      name={session.name}
      heard={quietMood(session)}
      line={own?.isPending ? sessionWord(session) : sessionLine(session, jobs?.data, own?.data)}
    />
  );
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-2">
      <h2 id={heading} className="text-base font-semibold">
        {t("oneChat.heinzels")}
      </h2>
      <ul className="divide-y divide-border rounded-lg border border-border bg-card">
        {active.map((session, index) => row(session, jobs[index], own[index]))}
        {files.map((one) => (
          <FileRow key={`${one.namespace}:${one.name}`} one={one} zone={zone} />
        ))}
        {elsewhere.map((one) => (
          <NeighbourRow key={`${one.connection}:${one.id}`} one={one} face={FACE} />
        ))}
        {retired.map((session) => row(session))}
      </ul>
    </section>
  );
}
