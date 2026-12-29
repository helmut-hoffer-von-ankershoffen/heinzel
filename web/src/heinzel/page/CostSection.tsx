// What a Heinzel cost, inside it: this month in all as the words of its line; below it each of its jobs and the talk
// with its person, and how much the jobs may use in a day. The numbers are hz's own record of every request
// (`hz ai usage`).
import { useQuery } from "@tanstack/react-query";
import { useId } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaUsageRow } from "@/api/schema";
import { LimitChoice } from "@/heinzel/jobs/DayLimit";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import { t } from "@/i18n";
import { money } from "@/lib/cost";

const REFRESH_MS = 60_000;

const sum = (rows: SchemaUsageRow[], of: (row: SchemaUsageRow) => number) =>
  rows.reduce((before, row) => before + of(row), 0);

/** `words` for a price; `unpriced` requests had none, and then it is not little but unknown. */
const priced = (usd: number, unpriced: number, words: () => string) =>
  unpriced === 0 ? words() : usd > 0 ? t("page.cost.noPrice.some", { words: words() }) : t("page.cost.noPrice");

/** What each of its `jobs` used this month, and what is left of `all` for the talk with its person. */
function Month({ all, jobs }: { all: SchemaUsageRow; jobs: SchemaUsageRow[] }) {
  const talks = all.runs - sum(jobs, (row) => row.runs);
  const rows = [
    ...jobs.map((row) => ({
      key: row.key,
      name: row.name,
      words: priced(row.cost_usd, row.unpriced, () =>
        t(row.runs === 1 ? "page.cost.run" : "page.cost.runs", { money: money(row.cost_usd), count: row.runs }),
      ),
    })),
  ];
  if (talks > 0) {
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

const useUsage = () =>
  useQuery({
    queryKey: keys.ai.usage("month"),
    queryFn: () => unwrap(api.GET("/ai/usage", { params: { query: { period: "month", by: "heinzel" } } })),
    retry: false,
    refetchInterval: ({ state }) => (state.error ? false : REFRESH_MS),
  });

/** Who pays for it: the subscription, or what it cost its person this month. */
export function useMonthWords(
  sessionId: string,
  name: string,
  billing: "plan" | "api" | null | undefined,
  ai: string,
): string | null {
  const usage = useUsage();
  const all = usage.data?.breakdowns.heinzel?.find((row) => row.key === sessionId);
  // Nobody knows yet whether it cost something. A read that failed is pending again with the next one: the line stays.
  if (!usage.isFetched) return null;
  if (!all)
    return billing === "plan"
      ? t("page.pays.plan", { ai, name })
      : t(billing === "api" ? "page.pays.api" : "page.cost.nothing", { name });
  const paid = all.cost_usd - all.covered_usd >= 0.000001;
  if (billing === "plan" && !paid) return t("page.pays.plan", { ai, name });
  if (all.unpriced > 0 && !paid) return t("page.cost.unknown", { name });
  if (!paid) return t("page.cost.covered", { name });
  return t("page.cost.soFar", {
    name,
    words: priced(all.cost_usd, all.unpriced, () => money(all.cost_usd - all.covered_usd)),
  });
}

export function CostSection({ sessionId, name }: { sessionId: string; name: string }) {
  const usage = useUsage();
  const stands = useHeinzelJobs(sessionId).data;
  const all = usage.data?.breakdowns.heinzel?.find((row) => row.key === sessionId);
  const jobs = (usage.data?.breakdowns.job ?? []).filter((row) => row.key.startsWith(`${sessionId}/`));
  const heading = useId();
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-3">
      <h4 id={heading} className="text-sm font-medium">
        {t("page.cost", { name })}
      </h4>
      {all && all.covered_usd > 0 && <p className="text-sm">{t("page.cost.worth")}</p>}
      {all && <Month all={all} jobs={jobs} />}
      {stands && stands.jobs.length > 0 ? (
        <LimitChoice sessionId={sessionId} jobs={stands} />
      ) : (
        !all && !usage.isPending && <p className="text-sm text-muted-foreground">{t("page.cost.onlyChat", { name })}</p>
      )}
    </section>
  );
}
