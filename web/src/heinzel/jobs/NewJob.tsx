// "Give it a job": the same fields as a job has, empty, and one press. Half a sentence is no job yet, so this one does
// not save itself; from then on it does.
import { Check, X } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { reasonOf } from "./JobAsks";
import { JobFields } from "./JobFields";
import { useSaveJob } from "./queries";
import type { HeinzelJob, HeinzelJobs } from "./types";

const EMPTY: HeinzelJob = {
  job_id: "",
  title: "",
  task: "",
  when: { times: ["07:00"], days: [], every_minutes: null, first: null, last: null },
  tell: "every-time",
  today: false,
  thinking: null,
};

export function NewJob({
  sessionId,
  name,
  before,
  onClose,
}: {
  sessionId: string;
  name: string;
  before: HeinzelJobs;
  /** The job hz has made of it, or null when nothing was written. */
  onClose: (jobId: string | null) => void;
}) {
  const [job, setJob] = useState(EMPTY);
  const [missing, setMissing] = useState(false);
  const save = useSaveJob(sessionId);
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => form.current?.querySelector("textarea")?.focus(), []);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (save.isPending) return;
    if (!job.task.trim()) {
      setMissing(true);
      form.current?.querySelector("textarea")?.focus();
      return;
    }
    const known = new Set(before.jobs.map((view) => view.job.job_id));
    save.mutate(
      { words: job },
      {
        onSuccess: ({ jobs }) => onClose(jobs.find((view) => !known.has(view.job.job_id))?.job.job_id ?? null),
      },
    );
  };
  return (
    <form
      ref={form}
      onSubmit={submit}
      aria-label={t("jobs.give")}
      className="flex flex-col gap-3 rounded-lg border border-border bg-card p-3 text-sm"
    >
      <JobFields
        job={job}
        name={name}
        missing={missing}
        onChange={(change) => {
          setMissing(false);
          setJob({ ...job, ...change });
        }}
      />
      {save.isError && <p role="alert">{reasonOf(save.error)}</p>}
      <PaneActions align="end" words="all" className="mt-0">
        <PaneAction icon={X} onClick={() => onClose(null)}>
          {t("jobs.cancel")}
        </PaneAction>
        <PaneAction icon={Check} primary type="submit" disabled={save.isPending}>
          {t("jobs.giveThis")}
        </PaneAction>
      </PaneActions>
    </form>
  );
}
