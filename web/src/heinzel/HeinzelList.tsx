// Your Heinzels, each with its picture, its name and what it does next; a press opens its page. Those that keep to a
// file of yours or your team's stand in the same list and open that file's page.
import { useQueries } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { type ReactNode, useId } from "react";
import { Link } from "react-router";
import type { SchemaHeinzelSummary, SchemaSessionSummary } from "@/api/client";
import { t } from "@/i18n";
import { useCalendarZone } from "@/layout/agenda";
import { contractPath } from "@/layout/navigation";
import { ActivityFace } from "./ActivityFace";
import { type Activity, sessionWord } from "./activity";
import { readJobs } from "./jobs/queries";
import type { HeinzelJobs } from "./jobs/types";
import { momentWords } from "./jobs/when";

/** States that say something of now; the others say only that nothing happens, which its next run says better. */
const TELLING: readonly (Activity | undefined)[] = ["stuck", "waiting_for_you", "overloaded", "working"];

const next = (iso: string, zone: string | undefined) =>
  t("heinzels.next", { when: momentWords(iso, zone).replace(/^today /, "") });

/** What it does next by its jobs, or why it does nothing by itself. */
function planned({ jobs, service, problem, zone }: HeinzelJobs): string {
  const on = jobs.filter((view) => view.state === "on");
  if (jobs.length === 0) return t("heinzels.noJob");
  if (on.length === 0) return t("jobs.state.paused");
  const first = on.flatMap((view) => view.next_run ?? []).sort((a, b) => Date.parse(a) - Date.parse(b))[0];
  return first && service && !problem ? next(first, zone) : t("heinzels.alone");
}

function sessionLine(session: SchemaSessionSummary, jobs: HeinzelJobs | undefined): string {
  if (session.state === "retired" || !jobs) return sessionWord(session);
  // One that works by older terms has its times elsewhere: its state is what is known here.
  if (jobs.jobs.length === 0 && session.contract_version) return sessionWord(session);
  const plan = planned(jobs);
  if (!TELLING.includes(session.activity)) return plan;
  return jobs.jobs.length === 0 ? sessionWord(session) : `${sessionWord(session)} · ${plan}`;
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

function Row({ to, face, name, line }: { to: string; face: ReactNode; name: string; line: string }) {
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
          <span className="block text-sm text-muted-foreground [overflow-wrap:anywhere]">{line}</span>
        </span>
        <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      </Link>
    </li>
  );
}

const FACE = "size-12 shrink-0 overflow-hidden";

export function HeinzelList({ sessions, files }: { sessions: SchemaSessionSummary[]; files: SchemaHeinzelSummary[] }) {
  const heading = useId();
  const zone = useCalendarZone();
  // Newest first as hz lists them; the retired ones, which do nothing more, come last.
  const active = sessions.filter(({ state }) => state !== "retired");
  const retired = sessions.filter(({ state }) => state === "retired");
  const jobs = useQueries({ queries: active.map(({ session_id: id }) => readJobs(id)) });
  if (sessions.length + files.length === 0) return null;
  const row = (session: SchemaSessionSummary, its?: HeinzelJobs) => (
    <Row
      key={session.session_id}
      to={`/heinzel/${session.session_id}`}
      face={<ActivityFace appearance={session.appearance} activity={session.activity} className={FACE} />}
      name={session.name}
      line={sessionLine(session, its)}
    />
  );
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-2">
      <h2 id={heading} className="text-base font-semibold">
        {t("oneChat.heinzels")}
      </h2>
      <ul className="divide-y divide-border rounded-lg border border-border bg-card">
        {active.map((session, index) => row(session, jobs[index]?.data))}
        {files.map((one) => {
          const qualified = `${one.namespace}:${one.name}`;
          return (
            <Row
              key={qualified}
              to={contractPath(qualified)}
              face={<ActivityFace appearance={undefined} className={FACE} />}
              name={one.title ?? one.name}
              line={fileLine(one, zone)}
            />
          );
        })}
        {retired.map((session) => row(session))}
      </ul>
    </section>
  );
}
