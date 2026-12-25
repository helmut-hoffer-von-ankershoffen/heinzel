// What a Heinzel is there for and its jobs, right below its look on its page (ADR 0194): another Heinzel it suggests
// first, then a card for each job, then "Give it a job". What keeps every job from starting, an AI it can't work through
// or no background service, is said once above them, beside the button that changes it.
import { Plus, Power } from "lucide-react";
import { useId, useRef, useState } from "react";
import { useDaemonStatus } from "@/api/daemon";
import { WrongAiLine } from "@/chat/WrongAiLine";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { useWrongAi } from "@/heinzel/wrongAi";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
import { requestOperation } from "@/lib/operationRun";
import { HeldUntilTomorrow } from "./DayLimit";
import { JobAsks } from "./JobAsks";
import { JobCard } from "./JobCard";
import { NewJob } from "./NewJob";
import { useHeinzelJobs } from "./queries";
import { RoleLine } from "./RoleLine";
import type { HeinzelJobs } from "./types";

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
  const [writing, setWriting] = useState(false);
  const [made, setMade] = useState<string | null>(null);
  const wrong = useWrongAi(sessionId);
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
  return (
    <>
      <RoleLine sessionId={sessionId} name={name} role={jobs.role} heading={role} />
      <section aria-labelledby={title} className="flex flex-col gap-3">
        <h2 id={title} ref={heading} tabIndex={-1} className="text-base font-semibold outline-none">
          {t("jobs.title")}
        </h2>
        {!retired && jobs.problem && (
          <WrongAiLine wrong={wrong ?? { says: jobs.problem, own: false }} settings="?settings=ai" />
        )}
        {!retired && <JobAsks sessionId={sessionId} name={name} look={look} about="heinzel" />}
        {!jobs.service && !retired && <NoService jobs={jobs} />}
        {!retired && jobs.jobs.length > 0 && <HeldUntilTomorrow sessionId={sessionId} jobs={jobs} />}
        {jobs.jobs.length === 0 && !writing && (
          <div className="flex flex-col gap-1 text-sm text-muted-foreground">
            <p>{t("jobs.none", { name })}</p>
            {!retired && <p>{t("jobs.noneExample")}</p>}
          </div>
        )}
        {jobs.jobs.length > 0 && (
          <ul className="flex flex-col gap-2">
            {jobs.jobs.map((view) => (
              <JobCard
                key={view.job.job_id}
                sessionId={sessionId}
                name={name}
                jobs={jobs}
                view={view}
                retired={retired}
                opened={jobs.jobs.length === 1 || view.job.job_id === made}
                heading={heading}
              />
            ))}
          </ul>
        )}
        {writing && (
          <NewJob
            sessionId={sessionId}
            name={name}
            before={jobs}
            onClose={(jobId) => {
              setMade(jobId);
              setWriting(false);
              heading.current?.focus();
            }}
          />
        )}
        {!retired && !writing && (
          <Button type="button" data-pane-action className="self-start" onClick={() => setWriting(true)}>
            <Plus aria-hidden />
            {t("jobs.give")}
          </Button>
        )}
      </section>
    </>
  );
}
