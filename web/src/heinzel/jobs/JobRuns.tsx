// The last runs of a job, each with its report, or with the reason why there is none.
import { Settings } from "lucide-react";
import { useState } from "react";
import { runsOnWords } from "@/chat/model/effort";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Prose } from "@/components/Prose";
import { Notes } from "@/components/TextCard";
import { limitSetting } from "@/heinzel/wrongAi";
import { t } from "@/i18n";
import { useJobRuns } from "./queries";
import type { JobRun } from "./types";
import { momentWords } from "./when";

/** A run this much after its time is said to be late. */
const LATE_MS = 5 * 60_000;

const upper = (text: string) => text.slice(0, 1).toUpperCase() + text.slice(1);

/** "Today at 07:25", and for a run that came late, what it was meant for too. */
export function runMoment(run: Pick<JobRun, "meant_for" | "started_at">, zone: string): string {
  const started = upper(momentWords(run.started_at, zone));
  if (!run.meant_for) return t("jobs.run.asked", { when: started });
  const late = new Date(run.started_at).getTime() - new Date(run.meant_for).getTime() > LATE_MS;
  return late
    ? t("jobs.run.late", { when: started, meant: momentWords(run.meant_for, zone) })
    : upper(momentWords(run.meant_for, zone));
}

/** The first line of a report as plain words, without the marks of a heading or a list. */
export const firstLine = (report: string): string =>
  (report.split("\n").find((line) => /[\p{L}\p{N}]/u.test(line)) ?? "")
    .replace(/^[\s#>*+-]+/, "")
    .replace(/[*_`]/g, "")
    .trim();

/** What a run says in one line: its report's first one, or why there is none. */
export function runLine(run: JobRun): string {
  if (run.outcome === "running") return t("jobs.run.running");
  if (run.outcome === "done" || run.outcome === "partly") return firstLine(run.report) || t("jobs.run.noReport");
  return run.reason || t(`jobs.run.${run.outcome}`);
}

/** One run in full. */
function RunDetails({ run: { outcome, reason, report, unread, limit, ran_on: on } }: { run: JobRun }) {
  return (
    <div className="flex min-w-0 flex-col gap-2 text-sm">
      {outcome === "running" && <p role="status">{t("jobs.run.running")}</p>}
      {outcome === "partly" && <p className="text-warn [overflow-wrap:anywhere]">{reason}</p>}
      {(outcome === "failed" || outcome === "skipped") && (
        <p className="text-warn [overflow-wrap:anywhere]">{reason || t(`jobs.run.${outcome}`)}</p>
      )}
      {limit && (
        <PaneActions>
          <PaneAction icon={Settings} to={limitSetting(limit)}>
            {t("chat.limit.change")}
          </PaneAction>
        </PaneActions>
      )}
      <Notes notes={unread ?? []} />
      {report && <Prose small>{report}</Prose>}
      {!report && outcome === "done" && <p className="text-muted-foreground">{t("jobs.run.noReport")}</p>}
      {on && <p className="text-muted-foreground">{t("jobs.run.ranOn", { model: runsOnWords(on) })}</p>}
    </div>
  );
}

function Run({ run, zone }: { run: JobRun; zone: string }) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <details
        className="rounded-lg border border-border px-3"
        onToggle={(event) => {
          // Something that folds inside a report arrives here too.
          if (event.target === event.currentTarget) setOpen(event.currentTarget.open);
        }}
      >
        <summary className="min-h-11 cursor-pointer content-center py-2">
          <span className="font-medium">{runMoment(run, zone)}</span>
          {!open && (
            <span className="block text-xs text-muted-foreground [overflow-wrap:anywhere]">{runLine(run)}</span>
          )}
        </summary>
        {open && (
          <div className="pb-3">
            <RunDetails run={run} />
          </div>
        )}
      </details>
    </li>
  );
}

export function JobRuns({
  sessionId,
  jobId,
  zone,
  working,
}: {
  sessionId: string;
  jobId: string;
  zone: string;
  working: boolean;
}) {
  const runs = useJobRuns(sessionId, jobId, working);
  if (runs.isError) return <p role="alert">{t("jobs.runs.unavailable")}</p>;
  if (!runs.data) return <p className="text-muted-foreground">{t("state.loading")}</p>;
  if (runs.data.length === 0) return <p className="text-muted-foreground">{t("jobs.runs.none")}</p>;
  return (
    <ol className="flex flex-col gap-2">
      {runs.data.map((run) => (
        <Run key={run.run_id} run={run} zone={zone} />
      ))}
    </ol>
  );
}
