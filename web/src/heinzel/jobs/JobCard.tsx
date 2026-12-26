// One job on the Heinzel's page: closed, its name, its times and how it stands; open, the job itself as a text box and a
// time, saved at once, with its last runs and what a person can do with it, each in words.
import { Pause, Play, RotateCw, Trash2 } from "lucide-react";
import { type RefObject, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/card";
import { ConfirmDialog } from "@/heinzel/page/ConfirmDialog";
import { t } from "@/i18n";
import { reasonOf } from "./JobAsks";
import { JobFields } from "./JobFields";
import { JobRuns, runLine, runMoment } from "./JobRuns";
import { useChangeJob, useTryJob } from "./queries";
import { Saved } from "./Saved";
import type { HeinzelJobs, JobView } from "./types";
import { useDraft } from "./useDraft";
import { momentWords, whenWords } from "./when";

/** On, paused or working now. */
function State({ view }: { view: JobView }) {
  if (view.last_run?.outcome === "running") return <Badge tone="primary">{t("jobs.state.working")}</Badge>;
  if (view.state === "paused") return <Badge>{t("jobs.state.paused")}</Badge>;
  return <Badge tone="ok">{t("jobs.state.on")}</Badge>;
}

/** When it runs next; what keeps every job from starting is said once, above them all. */
function nextWords(view: JobView, { service, zone, problem }: HeinzelJobs): string | null {
  if (view.state === "paused") return t("jobs.row.paused");
  return view.next_run && service && !problem ? t("jobs.row.next", { when: momentWords(view.next_run, zone) }) : null;
}

/** The job to write in, and one quiet word on whether hz has it. */
function Editor({ sessionId, name, view }: { sessionId: string; name: string; view: JobView }) {
  const { job, change, leave, again, missing, state, error } = useDraft(sessionId, view);
  return (
    <div className="flex flex-col gap-2">
      <JobFields job={job} name={name} missing={missing} onChange={change} onLeave={leave} />
      <p role="status" className="min-h-5 text-sm">
        {!missing && state === "saving" && t("jobs.save.saving")}
        {!missing && state === "saved" && <Saved />}
      </p>
      {state === "failed" && (
        <div data-row-actions="" className="flex flex-wrap items-center gap-3">
          <p role="alert">{t("jobs.save.failed", { reason: reasonOf(error) })}</p>
          <Button type="button" data-pane-action onClick={again}>
            {t("jobs.save.again")}
          </Button>
        </div>
      )}
    </div>
  );
}

export function JobCard({
  sessionId,
  name,
  jobs,
  view,
  retired,
  opened,
  heading,
}: {
  sessionId: string;
  name: string;
  jobs: HeinzelJobs;
  view: JobView;
  /** It keeps its job to read, and nothing of it changes. */
  retired: boolean;
  /** Open from the start: the only job, or one that was just written. */
  opened: boolean;
  /** Where the keyboard goes when the job is removed and its card with it. */
  heading: RefObject<HTMLElement | null>;
}) {
  const { job, last_run: last } = view;
  const [open, setOpen] = useState(opened);
  const [removing, setRemoving] = useState(false);
  const back = useRef<HTMLElement>(null);
  const change = useChangeJob(sessionId);
  const attempt = useTryJob(sessionId);
  const next = nextWords(view, jobs);
  const working = last?.outcome === "running" || attempt.isPending;
  const failure = attempt.isError
    ? t("jobs.tryFailed", { reason: reasonOf(attempt.error) })
    : change.isError
      ? reasonOf(change.error)
      : null;
  return (
    <li>
      <details
        open={open}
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
          {last && !open && (
            <span className="mt-1 line-clamp-2 text-muted-foreground [overflow-wrap:anywhere]">
              {t("jobs.row.last", { when: runMoment(last, jobs.zone), line: runLine(last) })}
            </span>
          )}
        </summary>
        {open && (
          <div className="flex min-w-0 flex-col gap-4 pb-3">
            {retired ? (
              <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{job.task}</p>
            ) : (
              <Editor sessionId={sessionId} name={name} view={view} />
            )}
            <div className="flex flex-col gap-2">
              <h4 className="text-xs font-medium text-muted-foreground">{t("jobs.runs.title")}</h4>
              <JobRuns sessionId={sessionId} jobId={job.job_id} zone={jobs.zone} working={working} />
            </div>
            {failure && <p role="alert">{failure}</p>}
            {!retired && (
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
            )}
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
