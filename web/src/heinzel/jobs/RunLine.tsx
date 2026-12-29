// A run of a job in the chat (ADR 0194): one quiet line with the job's name and the time it was meant for, instead of the
// task's words; the Heinzel's report follows as its answer. A run without a report says why in plain words.
import type { ReactNode, Ref } from "react";
import type { components } from "@/api/schema";
import { t } from "@/i18n";
import { knownZone, zoneTime } from "@/lib/zoneTime";
import { useHeinzelJobs, useJobRun } from "./queries";
import { momentWords } from "./when";

/** As a run on the Heinzel's page: this much after its time it is said to be late. */
const LATE_MS = 5 * 60_000;

export function RunLine({
  sessionId,
  run,
  at,
  seq,
  target,
  answered = false,
  children,
}: {
  sessionId: string;
  run: components["schemas"]["MessageJobRun"];
  /** When the run began. */
  at?: string;
  seq: number;
  /** The place a search of the chat jumps to. */
  target?: Ref<HTMLDivElement>;
  /** An answer stands below. When the run did not get done, it says why, in the Heinzel's words or in hz's. */
  answered?: boolean;
  children?: ReactNode;
}) {
  const zone = useHeinzelJobs(sessionId).data?.zone;
  const stopped = !answered && (run.outcome === "skipped" || run.outcome === "failed");
  const full = useJobRun(sessionId, run.run_id, stopped);
  const meant = run.meant_for;
  const late = meant && at && new Date(at).getTime() - new Date(meant).getTime() > LATE_MS;
  const line = !meant
    ? t("jobs.chat.asked", { title: run.title })
    : late
      ? t("jobs.chat.late", { title: run.title, meant: momentWords(meant, zone) })
      : t("jobs.chat.line", { title: run.title, time: zoneTime(new Date(meant), knownZone(zone) ? zone : undefined) });
  return (
    <div
      id={`message-${seq}`}
      ref={target}
      tabIndex={target ? -1 : undefined}
      data-job-run={run.outcome}
      className="flex min-w-0 flex-col gap-1 py-1 text-center text-xs text-muted-foreground outline-none [overflow-wrap:anywhere]"
    >
      <p>{line}</p>
      {stopped && (
        <p className="text-warn">
          {full.data?.reason || t(run.outcome === "failed" ? "jobs.run.failed" : "jobs.run.skipped")}
        </p>
      )}
      {children}
    </div>
  );
}
