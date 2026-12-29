import { Power } from "lucide-react";
import { useDaemonStatus } from "@/api/daemon";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
import { requestOperation } from "@/lib/operationRun";
import type { HeinzelJobs } from "./types";

/** No background service: what that means, and the one press that turns it on where hz runs on this computer. */
export function NoService({ jobs, wakes }: { jobs: HeinzelJobs; wakes: boolean }) {
  const here = isLocalServer();
  const status = useDaemonStatus(here);
  const alone = jobs.jobs.some(
    ({ job }) => job.when.times.length > 0 || job.when.every_minutes !== null || !!job.when.rule,
  );
  const next = !status.data?.installed ? "install" : status.data.paused ? "resume" : "restart";
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-warn p-3 text-sm">
      <p>{t(wakes ? "jobs.service.offWakes" : alone ? "jobs.service.off" : "jobs.service.offLater")}</p>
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
