// What stands after a yes: the job is on, when it runs next, and "Try it now".
import { Play } from "lucide-react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { reasonOf } from "./JobAsks";
import { useTryJob } from "./queries";
import type { HeinzelJobs } from "./types";
import { momentWords } from "./when";

export function OnLine({
  sessionId,
  name,
  jobs,
  jobId,
}: {
  sessionId: string;
  name: string;
  jobs: HeinzelJobs;
  jobId: string;
}) {
  const attempt = useTryJob(sessionId);
  const view = jobs.jobs.find((one) => one.job.job_id === jobId);
  if (!view || view.state !== "on") return null;
  const { title, when } = view.job;
  const alone = when.times.length > 0 || when.every_minutes !== null;
  const line = !alone
    ? t("jobs.done.asked", { title })
    : jobs.service && view.next_run
      ? t("jobs.done.next", { title, when: momentWords(view.next_run, jobs.zone) })
      : t("jobs.done.noService", { title });
  const working = attempt.isPending || view.last_run?.outcome === "running";
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border bg-card p-3">
      <p role="status" className="[overflow-wrap:anywhere]">
        {line}
      </p>
      {attempt.isError && <p role="alert">{t("jobs.tryFailed", { reason: reasonOf(attempt.error) })}</p>}
      {working ? (
        <p role="status" className="text-muted-foreground">
          {t("jobs.trying", { name })}
        </p>
      ) : (
        <Button
          type="button"
          data-pane-action
          className="self-start"
          onClick={() => {
            if (!attempt.isPending) attempt.mutate(jobId);
          }}
        >
          <Play aria-hidden />
          {t("jobs.try")}
        </Button>
      )}
    </div>
  );
}
