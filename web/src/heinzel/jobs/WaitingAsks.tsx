// On Today: every question of a Heinzel that waits for the person, as the same card as in its chat. Only the Heinzels
// that wait are read; one that was answered here keeps its line, with "Try it now", for this visit.
import { useQueries } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useHeinzelSessions } from "@/api/queries";
import { appearanceLook } from "@/heinzel/look";
import { t } from "@/i18n";
import { JobAsks } from "./JobAsks";
import { readJobs } from "./queries";

/** The Heinzels whose questions stand on Today now. */
export function useWaitingAsks() {
  const sessions = (useHeinzelSessions().data?.sessions ?? []).filter(({ state }) => state !== "retired");
  const [kept, setKept] = useState<readonly string[]>([]);
  const read = sessions.filter(({ session_id: id, waiting_count: count }) => count > 0 || kept.includes(id));
  const jobs = useQueries({ queries: read.map(({ session_id: id }) => readJobs(id)) });
  const shown = read.filter(({ session_id: id }, index) => kept.includes(id) || jobs[index]?.data?.asks.length);
  const fresh = shown.filter(({ session_id: id }) => !kept.includes(id)).map(({ session_id: id }) => id);
  if (fresh.length > 0) setKept([...kept, ...fresh]);
  return { shown, open: jobs.reduce((sum, { data }) => sum + (data?.asks.length ?? 0), 0) };
}

export function WaitingAsks({ shown }: { shown: ReturnType<typeof useWaitingAsks>["shown"] }) {
  const title = useId();
  if (shown.length === 0) return null;
  return (
    <section aria-labelledby={title} className="mb-3 flex max-w-2xl flex-col gap-2">
      <h2 id={title} className="text-sm font-semibold">
        {t("jobs.today")}
      </h2>
      {shown.map(({ session_id: id, name, appearance }) => (
        <JobAsks key={id} sessionId={id} name={name} look={appearanceLook(appearance)} />
      ))}
    </section>
  );
}
