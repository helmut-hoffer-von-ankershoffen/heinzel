// What a Heinzel is there for and its jobs, right below its look on its page (ADR 0194): its open questions first, then
// a row for each job, then "Give it a job". Without the background service no job starts by itself, and one sentence
// says so beside the button that turns it on.
import { Plus, Power } from "lucide-react";
import { useId, useRef, useState } from "react";
import { useDaemonStatus } from "@/api/daemon";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
import { requestOperation } from "@/lib/operationRun";
import { JobAsks } from "./JobAsks";
import { JobForm } from "./JobForm";
import { JobRow } from "./JobRow";
import { useHeinzelJobs } from "./queries";
import { RoleLine } from "./RoleLine";
import type { HeinzelJob, HeinzelJobs } from "./types";

/** No background service: what that means, and the one press that turns it on where hz runs on this computer. */
function NoService({ jobs }: { jobs: HeinzelJobs }) {
  const here = isLocalServer();
  const status = useDaemonStatus(here);
  const alone = jobs.jobs.some(({ job }) => job.when.times.length > 0 || job.when.every_minutes !== null);
  const next = !status.data?.installed ? "install" : status.data.paused ? "resume" : "restart";
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-warn p-3 text-sm">
      <p>{t(alone ? "jobs.service.off" : "jobs.service.offLater")}</p>
      {here ? (
        <Button
          type="button"
          data-pane-action
          className="self-start"
          disabled={!status.data}
          onClick={() =>
            requestOperation({
              method: "POST",
              path: `/system/daemon/${next}`,
              query: {},
              body: null,
              read_only: false,
              show_command: true,
              command: "",
              summary: t("jobs.service.summary"),
            })
          }
        >
          <Power aria-hidden />
          {t("jobs.service.on")}
        </Button>
      ) : (
        <p className="text-muted-foreground">{t("jobs.service.elsewhere")}</p>
      )}
    </div>
  );
}

export function JobsSection({
  sessionId,
  name,
  look,
  retired = false,
}: {
  sessionId: string;
  name: string;
  look: HeinzelLook;
  /** A retired Heinzel keeps its jobs to read; it takes no new one. */
  retired?: boolean;
}) {
  const query = useHeinzelJobs(sessionId);
  const title = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const role = useRef<HTMLHeadingElement>(null);
  const opener = useRef<HTMLElement>(null);
  const [form, setForm] = useState<{ job: HeinzelJob | null } | null>(null);
  const jobs = query.data;
  if (!jobs)
    return (
      <section aria-label={t("jobs.title")}>
        {query.isError ? (
          <p role="alert" className="text-sm">
            {t("jobs.unavailable")}
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">{t("state.loading")}</p>
        )}
      </section>
    );
  // A job that waits for its first yes is its card; a row is for what runs or has run.
  const rows = jobs.jobs.filter((view) => view.state !== "waiting");
  const start = (job: HeinzelJob | null) => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setForm({ job });
  };
  return (
    <>
      <RoleLine sessionId={sessionId} name={name} role={jobs.role} heading={role} />
      <section aria-labelledby={title} className="flex flex-col gap-3">
        <h2 id={title} ref={heading} tabIndex={-1} className="text-base font-semibold outline-none">
          {t("jobs.title")}
        </h2>
        {/* The form shows its own question as its last step: not a second time below it. */}
        {!form && !retired && <JobAsks sessionId={sessionId} name={name} look={look} />}
        {rows.length === 0 && jobs.asks.length === 0 && (
          <div className="flex flex-col gap-1 text-sm text-muted-foreground">
            <p>{t("jobs.none", { name })}</p>
            {!retired && <p>{t("jobs.noneExample")}</p>}
          </div>
        )}
        {rows.length > 0 && (
          <ul className="flex flex-col gap-2">
            {rows.map((view) => (
              <JobRow
                key={view.job.job_id}
                sessionId={sessionId}
                jobs={jobs}
                view={view}
                heading={heading}
                onChange={() => start(view.open_ask?.job ?? view.job)}
              />
            ))}
          </ul>
        )}
        {!jobs.service && !retired && <NoService jobs={jobs} />}
        {!retired && (
          <Button type="button" data-pane-action className="self-start" onClick={() => start(null)}>
            <Plus aria-hidden />
            {t("jobs.give")}
          </Button>
        )}
      </section>
      {form && (
        <JobForm
          sessionId={sessionId}
          name={name}
          look={look}
          job={form.job}
          opener={opener}
          onClose={() => setForm(null)}
        />
      )}
    </>
  );
}
