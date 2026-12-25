// The question about what a Heinzel's jobs may use in a day (ADR 0203): more, no limit, or going on today. It lowers its
// limit when its person says so; everything else waits for this press, for a page it read could have said it.
import { t } from "@/i18n";
import { dollars } from "./DayLimit";
import { QuestionCard, type QuestionProps } from "./QuestionCard";
import type { DayAsk as Asked, HeinzelJobs } from "./types";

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
      {day.go_on && (
        <p>
          {t("jobs.day.goOn", { used: dollars(limit.used_usd), more: limit.usd === null ? "" : dollars(limit.usd) })}
        </p>
      )}
      <p className="text-muted-foreground">{t("jobs.day.means")}</p>
    </QuestionCard>
  );
}
