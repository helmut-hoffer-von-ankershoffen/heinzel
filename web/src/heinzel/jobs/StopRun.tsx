// The one press that ends a run in a folder (ADR 0224): it may take an hour and runs commands, so its person can end it
// from the job itself, as in the chat. What is done stays done, and the run says that it was stopped.
import { Square } from "lucide-react";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { folderIn } from "./Folder";
import { useStopRun } from "./queries";
import type { HeinzelJobs, JobView } from "./types";

export function StopRun({ sessionId, jobs, view }: { sessionId: string; jobs: HeinzelJobs; view: JobView }) {
  const stop = useStopRun(sessionId);
  const run = view.last_run;
  if (run?.outcome !== "running" || !folderIn(jobs.access)) return null;
  // The command that runs now needs a moment to end; the press is not offered again for the same run.
  const asked = stop.isPending || (stop.isSuccess && stop.variables === run.run_id);
  return (
    <>
      <Button
        type="button"
        data-pane-action
        className="min-h-11"
        disabled={asked}
        onClick={() => stop.mutate(run.run_id)}
      >
        <Square aria-hidden />
        {t(asked ? "jobs.stop.asked" : "jobs.stop")}
      </Button>
      {stop.isError && <p role="alert">{reasonOf(stop.error)}</p>}
    </>
  );
}
