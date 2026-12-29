// What a job runs on, asked of hz before anything is saved (ADR 0227), and the lines under a card about a job: what
// does it now, and whether a yes makes it dearer.
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaJobModelView } from "@/api/schema";
import { runsOnWords } from "@/chat/model/effort";
import { t } from "@/i18n";
import type { HeinzelJob } from "./types";
import { withVersion } from "./words";

/** A job has one of the two: a simple choice, or a model and an effort by name. */
export type RunsOnChoice = Pick<HeinzelJob, "thinking" | "runs_on">;
export const choiceOf = ({ thinking, runs_on }: RunsOnChoice): RunsOnChoice => ({ thinking, runs_on: runs_on ?? null });
export const sameChoice = (one: RunsOnChoice, other: RunsOnChoice) =>
  one.thinking === other.thinking &&
  one.runs_on?.model === other.runs_on?.model &&
  one.runs_on?.effort === other.runs_on?.effort;

/** What the job runs on, and what it would with `choice`; nothing is saved by it. */
export const useJobModel = (sessionId: string, jobId: string, choice: RunsOnChoice | null, enabled = true) =>
  useQuery({
    queryKey: keys.heinzel.jobModel(sessionId, jobId, JSON.stringify(choice)),
    queryFn: () =>
      unwrap(
        api.GET("/heinzel/job-model", {
          params: {
            query: {
              session_id: sessionId,
              job_id: jobId,
              ...(choice && {
                ...(choice.thinking && { thinking: choice.thinking }),
                model: choice.runs_on?.model ?? "",
                ...(choice.runs_on?.effort && { effort: choice.runs_on.effort }),
              }),
            },
          },
        }),
      ),
    retry: false,
    enabled,
    // Another choice is looked at while the one before stays on the screen.
    placeholderData: (before: SchemaJobModelView | undefined) => before,
  });

/** Under a card about a job: which model does it now, and whether a yes makes it dearer. */
export function JobCosts({ sessionId, job, was }: { sessionId: string; job: HeinzelJob; was: HeinzelJob | null }) {
  const choice = choiceOf(job);
  const other = !!was && !sameChoice(choice, choiceOf(was));
  const { data, isError, isPending } = useJobModel(sessionId, job.job_id, choice, other);
  if (!other) return null;
  if (isPending) return <p className="text-muted-foreground">{t("jobs.costs.asking")}</p>;
  const says = isError || data?.problem ? t("jobs.costs.unknown") : data?.warning;
  return (
    <>
      {/* Not twice: the model named above as "until now" is mostly the one that does it now. */}
      {data?.now && data.now.title !== was.runs_on?.title && (
        <p className="text-muted-foreground">
          {t("jobs.costs.now", {
            model: runsOnWords({ ...data.now, title: withVersion(data.now.model, data.now.title) }),
          })}
        </p>
      )}
      {says && <p className="text-warn">{says}</p>}
    </>
  );
}
