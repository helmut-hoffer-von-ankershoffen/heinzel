// The question about what a Heinzel's jobs may use in a day (ADR 0203): more, no limit, or going on today. It lowers its
// limit when its person says so; everything else waits for this press, for a page it read could have said it.
import { t } from "@/i18n";
import { money } from "@/lib/cost";
import { dollars } from "./DayLimit";
import { QuestionCard, type QuestionProps } from "./QuestionCard";
import type { DayAsk as Asked, HeinzelJobs } from "./types";

/** What one yes allows today, added up: what is left of the asked amount, and what that makes with what was used. */
function today({ go_on, no_limit, usd }: Asked, limit: HeinzelJobs["limit"]) {
  const most = usd ?? limit.usd;
  if (no_limit || most === null) return t("jobs.day.unlimited");
  if (limit.unpriced) return t("jobs.day.unknown");
  const more = go_on ? most : Math.max(0, most - limit.counted_usd);
  return t("jobs.day.today", { more: dollars(more), all: dollars(limit.used_usd + more) });
}

export function DayAsk({ day, limit, ...question }: QuestionProps & { day: Asked; limit: HeinzelJobs["limit"] }) {
  const now = limit.usd === null ? t("jobs.limit.none") : t("jobs.limit.upTo", { usd: dollars(limit.usd) });
  const more = day.no_limit
    ? t("jobs.limit.none")
    : day.usd !== null && t("jobs.limit.upTo", { usd: dollars(day.usd) });
  return (
    <QuestionCard
      {...question}
      asks={t(more ? "jobs.day.asks" : "jobs.day.asks.goOn", { name: question.name })}
      yes={t(more ? "jobs.day.yes" : "jobs.held.goOn")}
      no={t("jobs.other.no")}
    >
      {more && <p>{t("jobs.day.more", { more, now })}</p>}
      {limit.until !== null && <p>{t("jobs.day.paused", { used: money(limit.used_usd) })}</p>}
      <p>{today(day, limit)}</p>
      <p className="text-muted-foreground">{t("jobs.day.means")}</p>
    </QuestionCard>
  );
}
