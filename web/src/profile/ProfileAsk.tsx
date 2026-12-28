// The question whether a Heinzel may write into the profile (ADR 0218): the whole text as it would be, beside the one of
// today, because the yes covers exactly that and every Heinzel goes by it.
import { Part } from "@/heinzel/jobs/JobAsk";
import { QuestionCard, type QuestionProps } from "@/heinzel/jobs/QuestionCard";
import type { HeinzelAsk } from "@/heinzel/jobs/types";
import { lines } from "@/heinzel/jobs/words";
import { t } from "@/i18n";

export function ProfileAsk({ profile, ...question }: QuestionProps & { profile: NonNullable<HeinzelAsk["profile"]> }) {
  const { before, after } = profile;
  return (
    <QuestionCard {...question} asks={t("mine.ask")} yes={t("mine.ask.yes")} no={t("mine.ask.no")}>
      <p className="text-muted-foreground">{t("mine.ask.all")}</p>
      <Part
        label={t("mine.ask.text")}
        now={after.trim() ? lines(after) : t("mine.ask.empty")}
        before={before.trim() ? lines(before) : null}
      />
    </QuestionCard>
  );
}
