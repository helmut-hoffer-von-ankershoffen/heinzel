// What one job runs on: hz's own choice, one of the three simple ones, or a model and an effort by name. Each choice says
// which model it means. What will cost clearly more than now is said before it is saved, and waits for a press.
import { useEffect, useId, useState } from "react";
import { runsOnWords } from "@/chat/model/effort";
import { ModelRows } from "@/chat/model/ModelChoice";
import type { ModelChange } from "@/chat/model/useChatModel";
import { StableSelect } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { choiceOf, type RunsOnChoice, sameChoice, useJobModel } from "@/heinzel/jobs/JobCosts";
import type { HeinzelJob, Thinking } from "@/heinzel/jobs/types";
import { t } from "@/i18n";

const SIMPLE: readonly (Thinking | null)[] = [null, "quick", "normal", "thorough"];
/** The value of the last choice in the list: a model by its name. */
const NAMED = "named";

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
  const kept = choiceOf(job);
  const [asked, setAsked] = useState<RunsOnChoice | null>(null);
  const [naming, setNaming] = useState(false);
  const shown = asked ?? kept;
  const read = useJobModel(sessionId, job.job_id, asked ?? (isNew ? kept : null));
  const view = read.data;
  const fresh = !read.isPlaceholderData && !read.isFetching && read.isSuccess;
  // Where hz can't say what the job runs on, it can't say what a choice costs either.
  const unknown = !!view?.problem;
  const waits = asked !== null && fresh && (view?.costs_more === true || unknown);
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each answer of hz
  useEffect(() => {
    if (asked === null || !fresh || waits) return;
    onChange(asked);
    setAsked(null);
  }, [asked, fresh, waits, view]);
  const pick = (choice: RunsOnChoice) => {
    if (isNew) return onChange(choice);
    // What was chosen for another AI can be chosen again for the one it has now.
    setAsked(sameChoice(choice, kept) && !view?.instead ? null : choice);
  };
  const means = (thinking: Thinking | null) => {
    const on = view?.simple.find((one) => one.thinking === thinking)?.runs_on;
    const word = t(thinking ? `jobs.field.thinking.${thinking}` : "intelligence.level.auto");
    return on ? t("jobs.field.model.means", { word, model: runsOnWords(on) }) : word;
  };
  const named = naming || !!shown.runs_on;
  // A choice that does not count shows what the job really runs on, so that it can be made again.
  const counts = asked || !view?.instead ? shown.runs_on : null;
  const model = counts?.model ?? view?.would?.model ?? undefined;
  const effort = counts?.effort ?? view?.would?.effort ?? null;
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
        tier: null,
        why: "",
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
      {(waits || (isNew && fresh && (view?.costs_more || unknown))) && (
        <p role="status" className="text-sm text-warn">
          {unknown ? t("jobs.costs.unknown") : view?.warning}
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
