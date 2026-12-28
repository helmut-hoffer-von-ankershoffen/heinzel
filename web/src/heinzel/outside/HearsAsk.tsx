// The question whether an outside agent may hear what a Heinzel read of the person's data (ADR 0247): who hears it, whose
// AI that is, and the very words that would go out.
import { Part } from "@/heinzel/jobs/JobAsk";
import { QuestionCard, type QuestionProps } from "@/heinzel/jobs/QuestionCard";
import type { HeinzelAsk } from "@/heinzel/jobs/types";
import { together } from "@/heinzel/jobs/when";
import { lines, seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";

export function HearsAsk({ hears, ...question }: QuestionProps & { hears: NonNullable<HeinzelAsk["hears"]> }) {
  const { agent, company, token, kinds, task, answer, more } = hears;
  return (
    <QuestionCard
      {...question}
      asks={t("outside.ask", {
        agent: seen(agent),
        name: question.name,
        kinds: together(kinds.map((kind) => t(`jobs.may.kind.${kind}`))),
      })}
      yes={t("outside.yes")}
      no={t("outside.no")}
    >
      <p>
        {company ? t("outside.goes", { company }) : t("outside.goes.unknown")}
        {!token && ` ${t("outside.claim")}`}
      </p>
      <Part label={t("outside.task")} now={lines(task)} before={null} />
      <Part label={t("outside.answer")} now={lines(answer)} before={null} />
      {more > 0 && <p>{t(more === 1 ? "outside.more.one" : "outside.more.many", { count: more })}</p>}
      <p className="text-muted-foreground">{t("outside.holds")}</p>
    </QuestionCard>
  );
}
