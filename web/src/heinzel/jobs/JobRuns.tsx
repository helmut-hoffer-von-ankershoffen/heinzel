// The last runs of a job: each with its report and, below, what the Heinzel saw, every command with its outcome in words
// and what it printed as plain text. A command that gave no answer is said to be not known, never good.
import { useState } from "react";
import { Prose } from "@/components/Prose";
import { Badge } from "@/components/ui/card";
import { t } from "@/i18n";
import { useJobRun, useJobRuns } from "./queries";
import type { CommandAnswer, JobRun } from "./types";
import { momentWords } from "./when";
import { seen } from "./words";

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
  if (run.outcome === "done") return firstLine(run.report) || t("jobs.run.noReport");
  return run.reason || t(`jobs.run.${run.outcome}`);
}

function outcomeWords(answer: CommandAnswer): string {
  if (answer.outcome === "failed" && answer.exit_code !== null)
    return t("jobs.saw.failedCode", { code: answer.exit_code });
  return t(`jobs.saw.${answer.outcome}`);
}

function Answer({ answer }: { answer: CommandAnswer }) {
  const good = answer.outcome === "answered";
  return (
    <li className="flex min-w-0 flex-col gap-1">
      <p className="[overflow-wrap:anywhere]">
        <span className="font-medium">{answer.says}</span>
        <Badge tone={good ? "neutral" : "warn"} className="ml-2 align-middle">
          {outcomeWords(answer)}
        </Badge>
      </p>
      <code className="font-mono text-xs whitespace-pre-wrap text-muted-foreground [overflow-wrap:anywhere]">
        {seen(answer.command)}
      </code>
      {answer.note && <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{answer.note}</p>}
      {answer.output.trim() ? (
        <section
          // biome-ignore lint/a11y/noNoninteractiveTabindex: a box that scrolls must be reachable with the keyboard
          tabIndex={0}
          aria-label={t("jobs.saw.output", { says: answer.says })}
          className="max-h-60 overflow-auto rounded-md bg-muted p-2"
        >
          <pre className="font-mono text-xs whitespace-pre-wrap [overflow-wrap:anywhere]">{answer.output}</pre>
        </section>
      ) : (
        good && <p className="text-xs text-muted-foreground">{t("jobs.saw.empty")}</p>
      )}
      {answer.cut && !answer.note && <p className="text-xs text-muted-foreground">{t("jobs.saw.cut")}</p>}
    </li>
  );
}

/** One run in full: its report, then what it saw. */
export function RunDetails({ sessionId, run }: { sessionId: string; run: JobRun }) {
  const full = useJobRun(sessionId, run.run_id, true, run.outcome === "running");
  const [open, setOpen] = useState(false);
  const { outcome, reason, report, answers } = full.data ?? run;
  return (
    <div className="flex min-w-0 flex-col gap-2 text-sm">
      {outcome === "running" && <p role="status">{t("jobs.run.running")}</p>}
      {(outcome === "failed" || outcome === "skipped") && (
        <p className="text-warn [overflow-wrap:anywhere]">{reason || t(`jobs.run.${outcome}`)}</p>
      )}
      {report && <Prose>{report}</Prose>}
      {!report && outcome === "done" && <p className="text-muted-foreground">{t("jobs.run.noReport")}</p>}
      {full.isError && <p role="alert">{t("jobs.saw.unavailable")}</p>}
      {answers.length > 0 && (
        <details open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
          <summary className="min-h-11 cursor-pointer content-center font-medium">
            {t("jobs.saw.title", { count: answers.length })}
          </summary>
          <ol className="mt-1 flex flex-col gap-4">
            {answers.map((answer, index) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: the answers stand in the order of the commands, for good
              <Answer key={index} answer={answer} />
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}

function Run({ sessionId, run, zone }: { sessionId: string; run: JobRun; zone: string }) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <details
        className="rounded-lg border border-border px-3"
        onToggle={(event) => {
          // A closing or opening of "What it saw" inside arrives here too.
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
            <RunDetails sessionId={sessionId} run={run} />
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
        <Run key={run.run_id} sessionId={sessionId} run={run} zone={zone} />
      ))}
    </ol>
  );
}
