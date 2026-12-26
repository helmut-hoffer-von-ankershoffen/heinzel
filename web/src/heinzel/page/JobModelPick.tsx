// What one job runs on: hz's own choice, one of the three simple ones, or a model and an effort by name. Each choice says
// which model it means. What will cost clearly more than now is said before it is saved, and waits for a press.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaJobModelView } from "@/api/schema";
import { runsOnWords } from "@/chat/model/effort";
import { ModelRows } from "@/chat/model/ModelChoice";
import type { ModelChange } from "@/chat/model/useChatModel";
import { StableSelect } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import type { HeinzelJob, Thinking } from "@/heinzel/jobs/types";
import { t } from "@/i18n";

const SIMPLE: readonly (Thinking | null)[] = [null, "quick", "normal", "thorough"];
/** The value of the last choice in the list: a model by its name. */
const NAMED = "named";

/** A job has one of the two. */
export type RunsOnChoice = Pick<HeinzelJob, "thinking" | "runs_on">;
const same = (one: RunsOnChoice, other: RunsOnChoice) =>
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

export function JobModelPick({
  sessionId,
  job,
  onChange,
}: Readonly<{
  sessionId: string;
  job: HeinzelJob;
  onChange: (change: RunsOnChoice) => void;
}>) {
  const id = useId();
  // A job that is not there yet is saved with a press of its own: there the sentence is enough.
  const isNew = !job.job_id;
  const kept: RunsOnChoice = { thinking: job.thinking, runs_on: job.runs_on ?? null };
  const [asked, setAsked] = useState<RunsOnChoice | null>(null);
  const [naming, setNaming] = useState(false);
  const shown = asked ?? kept;
  const read = useJobModel(sessionId, job.job_id, asked ?? (isNew ? kept : null));
  const view = read.data;
  const fresh = !read.isPlaceholderData && !read.isFetching && read.isSuccess;
  const waits = asked !== null && fresh && view?.costs_more === true;
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each answer of hz
  useEffect(() => {
    if (asked === null || !fresh || view?.costs_more) return;
    onChange(asked);
    setAsked(null);
  }, [asked, fresh, view]);
  const pick = (choice: RunsOnChoice) => {
    if (isNew) return onChange(choice);
    setAsked(same(choice, kept) ? null : choice);
  };
  const means = (thinking: Thinking | null) => {
    const on = view?.simple.find((one) => one.thinking === thinking)?.runs_on;
    const word = t(thinking ? `jobs.field.thinking.${thinking}` : "intelligence.level.auto");
    return on ? t("jobs.field.model.means", { word, model: runsOnWords(on) }) : word;
  };
  const named = naming || !!shown.runs_on;
  const model = shown.runs_on?.model ?? view?.would?.model ?? undefined;
  const effort = shown.runs_on ? (shown.runs_on.effort ?? view?.would?.effort ?? null) : (view?.would?.effort ?? null);
  const pickNamed = ({ model: other, effort: harder }: ModelChange) => {
    const offer = view?.models.find((one) => one.model === (other ?? model));
    const thinks = harder ?? shown.runs_on?.effort ?? null;
    pick({
      thinking: null,
      runs_on: {
        model: offer?.model ?? model ?? null,
        effort: offer?.efforts.some((one) => one.effort === thinks) ? thinks : null,
        access: null,
        title: offer?.title ?? "",
      },
    });
  };
  return (
    <div className="flex min-w-0 basis-full flex-col gap-2">
      <label htmlFor={id} className="text-xs font-medium text-muted-foreground">
        {t("jobs.field.model")}
      </label>
      <StableSelect
        id={id}
        value={named ? NAMED : (shown.thinking ?? "")}
        onValue={(value) => {
          setNaming(value === NAMED);
          if (value === NAMED) return;
          pick({ thinking: (value || null) as Thinking | null, runs_on: null });
        }}
        className="min-h-11 w-full max-w-sm rounded-lg border border-border bg-input px-3 py-2 text-base sm:text-sm"
      >
        {SIMPLE.map((one) => (
          <option key={one ?? ""} value={one ?? ""}>
            {means(one)}
          </option>
        ))}
        <option value={NAMED}>{t("jobs.field.model.named")}</option>
      </StableSelect>
      {named && view && view.models.length > 0 && (
        <fieldset aria-labelledby={`${id}-named`} className="flex max-w-sm flex-col gap-2 px-2">
          <h4 id={`${id}-named`} className="sr-only">
            {t("jobs.field.model.named")}
          </h4>
          <ModelRows
            models={view.models}
            model={model}
            thinks={effort}
            labelledBy={`${id}-named`}
            means={t("jobs.field.model.effort")}
            onPick={pickNamed}
          />
        </fieldset>
      )}
      {view?.instead && !asked && <p className="text-sm text-warn">{view.instead}</p>}
      {(waits || (isNew && fresh && view?.costs_more)) && (
        <p role="status" className="text-sm text-warn">
          {view?.warning}
        </p>
      )}
      {waits && (
        <div data-row-actions="" className="flex flex-wrap gap-2">
          <Button
            type="button"
            className="min-h-11"
            onClick={() => {
              onChange(shown);
              setAsked(null);
            }}
          >
            {t("jobs.field.model.take")}
          </Button>
          <Button
            type="button"
            variant="ghost"
            className="min-h-11"
            onClick={() => {
              setAsked(null);
              setNaming(false);
            }}
          >
            {t("jobs.field.model.keep")}
          </Button>
        </div>
      )}
      {(read.isError || view?.problem) && (
        <p role="alert" className="text-sm">
          {read.isError ? reasonOf(read.error) : view?.problem}
        </p>
      )}
    </div>
  );
}

/** Under a card about a job: whether a yes makes it clearly dearer. */
export function JobCosts({ sessionId, job, was }: { sessionId: string; job: HeinzelJob; was: HeinzelJob | null }) {
  const choice: RunsOnChoice = { thinking: job.thinking, runs_on: job.runs_on ?? null };
  const other = !!was && !same(choice, { thinking: was.thinking, runs_on: was.runs_on ?? null });
  const { data } = useJobModel(sessionId, job.job_id, choice, other);
  return other && data?.costs_more ? <p className="text-warn">{data.warning}</p> : null;
}
