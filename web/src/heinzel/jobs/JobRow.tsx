// One job on the Heinzel's page: closed, its times, how it stands and the last report's first line; open, everything the
// yes was given to, its last runs, and what a person can do with it, each in words.
import { Pause, PencilLine, Play, RotateCw, Trash2 } from "lucide-react";
import { type RefObject, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/card";
import { ConfirmDialog } from "@/heinzel/page/ConfirmDialog";
import { t } from "@/i18n";
import { JobText } from "./JobAsk";
import { reasonOf } from "./JobAsks";
import { JobRuns, runLine, runMoment } from "./JobRuns";
import { useChangeJob, useTryJob } from "./queries";
import type { HeinzelJobs, JobView } from "./types";
import { momentWords, whenWords } from "./when";

/** On, paused, working now, or waiting for the person. */
function State({ view }: { view: JobView }) {
  if (view.last_run?.outcome === "running") return <Badge tone="primary">{t("jobs.state.working")}</Badge>;
  if (view.open_ask) return <Badge tone="warn">{t("jobs.state.waiting")}</Badge>;
  if (view.state === "paused") return <Badge>{t("jobs.state.paused")}</Badge>;
  return <Badge tone="ok">{t("jobs.state.on")}</Badge>;
}

/** When it runs next; without the background service nothing starts it, which one box below says for all jobs. */
function nextWords(view: JobView, service: boolean, zone: string): string | null {
  if (view.problem) return null;
  if (view.state === "paused") return t("jobs.row.paused");
  return view.next_run && service ? t("jobs.row.next", { when: momentWords(view.next_run, zone) }) : null;
}

export function JobRow({
  sessionId,
  jobs,
  view,
  heading,
  onChange,
}: {
  sessionId: string;
  jobs: HeinzelJobs;
  view: JobView;
  /** Where the keyboard goes when the job is removed and its row with it. */
  heading: RefObject<HTMLElement | null>;
  onChange: () => void;
}) {
  const { job, last_run: last } = view;
  const [open, setOpen] = useState(false);
  const [removing, setRemoving] = useState(false);
  const back = useRef<HTMLElement>(null);
  const change = useChangeJob(sessionId);
  const attempt = useTryJob(sessionId);
  const next = nextWords(view, jobs.service, jobs.zone);
  const working = last?.outcome === "running" || attempt.isPending;
  const failure = attempt.isError
    ? t("jobs.tryFailed", { reason: reasonOf(attempt.error) })
    : change.isError
      ? reasonOf(change.error)
      : null;
  return (
    <li>
      <details
        className="rounded-lg border border-border bg-card px-3 text-sm"
        onToggle={(event) => {
          if (event.target === event.currentTarget) setOpen(event.currentTarget.open);
        }}
      >
        <summary className="cursor-pointer list-none py-3 [&::-webkit-details-marker]:hidden">
          <h3 className="flex items-start gap-2 font-semibold">
            <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{job.title}</span>
            <State view={view} />
          </h3>
          <span className="mt-1 block">{whenWords(job.when)}</span>
          {next && <span className="block text-muted-foreground">{next}</span>}
          {view.problem && <span className="block text-warn [overflow-wrap:anywhere]">{view.problem}</span>}
          {last && !open && (
            <span className="mt-1 line-clamp-2 text-muted-foreground [overflow-wrap:anywhere]">
              {t("jobs.row.last", { when: runMoment(last, jobs.zone), line: runLine(last) })}
            </span>
          )}
        </summary>
        {open && (
          <div className="flex min-w-0 flex-col gap-4 pb-3">
            {view.open_ask && <p className="text-warn">{t("jobs.row.asksChange")}</p>}
            <div className="flex flex-col gap-2">
              <h4 className="text-xs font-medium text-muted-foreground">{t("jobs.runs.title")}</h4>
              <JobRuns sessionId={sessionId} jobId={job.job_id} zone={jobs.zone} working={working} />
            </div>
            <JobText job={job} approved={null} home={jobs.home} together={jobs.together_minutes} times={false} />
            {failure && <p role="alert">{failure}</p>}
            <div data-row-actions="" className="flex flex-wrap gap-2">
              {view.state === "on" && (
                <Button
                  type="button"
                  data-pane-action
                  disabled={working}
                  onClick={() => {
                    change.reset();
                    attempt.mutate(job.job_id);
                  }}
                >
                  <Play aria-hidden />
                  {t(working ? "jobs.state.working" : "jobs.try")}
                </Button>
              )}
              <Button
                type="button"
                data-pane-action
                disabled={change.isPending}
                onClick={() => {
                  attempt.reset();
                  change.mutate({ job_id: job.job_id, change: view.state === "paused" ? "resume" : "pause" });
                }}
              >
                {view.state === "paused" ? <RotateCw aria-hidden /> : <Pause aria-hidden />}
                {t(view.state === "paused" ? "jobs.resume" : "jobs.pause")}
              </Button>
              <Button type="button" data-pane-action onClick={onChange}>
                <PencilLine aria-hidden />
                {t("jobs.change")}
              </Button>
              <Button
                type="button"
                data-pane-action
                className="text-bad"
                disabled={change.isPending}
                onClick={(event) => {
                  back.current = event.currentTarget;
                  setRemoving(true);
                }}
              >
                <Trash2 aria-hidden />
                {t("jobs.remove")}
              </Button>
            </div>
          </div>
        )}
      </details>
      {removing && (
        <ConfirmDialog
          title={t("jobs.removeTitle", { title: job.title })}
          confirm={t("jobs.remove")}
          cancel={t("jobs.removeKeep")}
          opener={back}
          busy={change.isPending}
          destructive
          onCancel={() => setRemoving(false)}
          onConfirm={() =>
            change.mutate(
              { job_id: job.job_id, change: "remove" },
              {
                onSuccess: () => {
                  back.current = heading.current;
                  setRemoving(false);
                },
                onError: () => setRemoving(false),
              },
            )
          }
        >
          <p>{t("jobs.removeMeans")}</p>
        </ConfirmDialog>
      )}
    </li>
  );
}
