// The question whether a Heinzel may answer in its chat with another model or think much harder (ADR 0227).
import { runsOnWords } from "@/chat/model/effort";
import { t } from "@/i18n";
import { QuestionCard, type QuestionProps } from "./QuestionCard";
import type { HeinzelAsk } from "./types";

export function TalkAsk({ talk, ...question }: QuestionProps & { talk: NonNullable<HeinzelAsk["talk"]> }) {
  const { would, today, line } = talk;
  return (
    <QuestionCard
      {...question}
      asks={t("jobs.talk.asks", { runs: [would.title, would.effort_title].filter(Boolean).join(", ") })}
      yes={t("jobs.day.yes")}
      no={t("jobs.other.no")}
    >
      {today && <p>{t("jobs.talk.today", { runs: runsOnWords(today) })}</p>}
      {/* With the same model only the effort changes: what the model is good for says nothing new. */}
      {line && would.model !== today?.model && <p className="text-muted-foreground">{line}</p>}
    </QuestionCard>
  );
}
