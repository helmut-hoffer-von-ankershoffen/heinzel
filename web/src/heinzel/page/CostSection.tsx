// "What it costs" on the Heinzel's page: this month in all, then each of its jobs and the talk with its person.
// The numbers are hz's own record of every request (`hz ai usage`); a Heinzel that used nothing yet has no such section.
import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaUsageRow } from "@/api/schema";
import { t } from "@/i18n";
import { costWords, money } from "@/lib/cost";

const REFRESH_MS = 60_000;

const sum = (rows: SchemaUsageRow[], of: (row: SchemaUsageRow) => number) =>
  rows.reduce((before, row) => before + of(row), 0);

export function CostSection({ sessionId }: { sessionId: string }) {
  const heading = useId();
  const usage = useQuery({
    queryKey: keys.ai.usage("month"),
    queryFn: () => unwrap(api.GET("/ai/usage", { params: { query: { period: "month", by: "heinzel" } } })),
    retry: false,
    refetchInterval: ({ state }) => (state.error ? false : REFRESH_MS),
  });
  const all = usage.data?.breakdowns.heinzel?.find((row) => row.key === sessionId);
  if (!all) return null;
  const jobs = (usage.data?.breakdowns.job ?? []).filter((row) => row.key.startsWith(`${sessionId}/`));
  const talks = all.runs - sum(jobs, (row) => row.runs);
  const rows = jobs.map((row) => ({
    key: row.key,
    name: row.name,
    words: t(row.runs === 1 ? "page.cost.run" : "page.cost.runs", { money: money(row.cost_usd), count: row.runs }),
  }));
  if (jobs.length > 0 && talks > 0) {
    const rest = money(Math.max(0, all.cost_usd - sum(jobs, (row) => row.cost_usd)));
    const words = t(talks === 1 ? "page.cost.answer" : "page.cost.answers", { money: rest, count: talks });
    rows.push({ key: "chat", name: t("page.cost.chat"), words });
  }
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-2">
      <h2 id={heading} className="text-base font-semibold">
        {t("page.cost")}
      </h2>
      <p className="text-sm">{t("page.cost.month", { cost: costWords(all.cost_usd, all.covered_usd) })}</p>
      {rows.length > 0 && (
        <dl className="grid grid-cols-[minmax(0,auto)_minmax(0,1fr)] gap-x-4 gap-y-1 text-sm">
          {rows.map(({ key, name, words }) => (
            <div key={key} className="contents">
              <dt className="text-muted-foreground [overflow-wrap:anywhere]">{name}</dt>
              <dd>{words}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}
