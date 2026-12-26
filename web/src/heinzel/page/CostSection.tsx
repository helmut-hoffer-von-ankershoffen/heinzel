// "What it costs" on the Heinzel's page: this month in all, then each of its jobs and the talk with its person, and how
// much the jobs may use in a day. The numbers are hz's own record of every request (`hz ai usage`). A Heinzel without a
// job that used nothing yet has no such section.
import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaUsageRow } from "@/api/schema";
import { LimitChoice } from "@/heinzel/jobs/DayLimit";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import { t } from "@/i18n";
import { costWords, money } from "@/lib/cost";

const REFRESH_MS = 60_000;

const sum = (rows: SchemaUsageRow[], of: (row: SchemaUsageRow) => number) =>
  rows.reduce((before, row) => before + of(row), 0);

/** `words` for a price; `unpriced` requests had none, and then it is not little but unknown. */
const priced = (usd: number, unpriced: number, words: () => string) =>
  unpriced === 0 ? words() : usd > 0 ? t("page.cost.noPrice.some", { words: words() }) : t("page.cost.noPrice");

/** `all` it used this month, then its `jobs`, and what is left for the talk with its person. */
function Month({ all, jobs }: { all: SchemaUsageRow; jobs: SchemaUsageRow[] }) {
  const talks = all.runs - sum(jobs, (row) => row.runs);
  const rows = [
    {
      key: "all",
      name: t("page.cost.month"),
      words: priced(all.cost_usd, all.unpriced, () => costWords(all.cost_usd, all.covered_usd)),
    },
    ...jobs.map((row) => ({
      key: row.key,
      name: row.name,
      words: priced(row.cost_usd, row.unpriced, () =>
        t(row.runs === 1 ? "page.cost.run" : "page.cost.runs", { money: money(row.cost_usd), count: row.runs }),
      ),
    })),
  ];
  if (jobs.length > 0 && talks > 0) {
    const rest = Math.max(0, all.cost_usd - sum(jobs, (row) => row.cost_usd));
    const words = priced(rest, all.unpriced - sum(jobs, (row) => row.unpriced), () =>
      t(talks === 1 ? "page.cost.answer" : "page.cost.answers", { money: money(rest), count: talks }),
    );
    rows.push({ key: "chat", name: t("page.cost.chat"), words });
  }
  return (
    <dl className="grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-4 gap-y-1 text-sm">
      {rows.map(({ key, name, words }) => (
        <div key={key} className="contents">
          <dt className="text-muted-foreground [overflow-wrap:anywhere]">{name}</dt>
          <dd>{words}</dd>
        </div>
      ))}
    </dl>
  );
}

export function CostSection({ sessionId, retired = false }: { sessionId: string; retired?: boolean }) {
  const heading = useId();
  const usage = useQuery({
    queryKey: keys.ai.usage("month"),
    queryFn: () => unwrap(api.GET("/ai/usage", { params: { query: { period: "month", by: "heinzel" } } })),
    retry: false,
    refetchInterval: ({ state }) => (state.error ? false : REFRESH_MS),
  });
  const stands = useHeinzelJobs(sessionId).data;
  const working = !retired && stands && stands.jobs.length > 0 ? stands : null;
  const all = usage.data?.breakdowns.heinzel?.find((row) => row.key === sessionId);
  if (!all && !working) return null;
  const jobs = (usage.data?.breakdowns.job ?? []).filter((row) => row.key.startsWith(`${sessionId}/`));
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-3">
      <h2 id={heading} className="text-base font-semibold">
        {t("page.cost")}
      </h2>
      {all && <Month all={all} jobs={jobs} />}
      {working && <LimitChoice sessionId={sessionId} jobs={working} />}
    </section>
  );
}
