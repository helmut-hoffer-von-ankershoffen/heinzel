// The question whether a skill may be written, changed or put away (ADR 0237): all of it as it would be, beside what
// stands there today, because the yes covers exactly that.
import { Part } from "@/heinzel/jobs/JobAsk";
import { QuestionCard, type QuestionProps } from "@/heinzel/jobs/QuestionCard";
import type { HeinzelAsk } from "@/heinzel/jobs/types";
import { lines, seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";
import { needsWords, titled } from "./words";

export function SkillAsk({ skill, ...question }: QuestionProps & { skill: NonNullable<HeinzelAsk["skill"]> }) {
  const { did, name, new_name: called, description, text, files, needs } = skill;
  const old = did !== "new";
  const differs = (now: string, was: string) => !old || now.trim() !== was.trim();
  return (
    <QuestionCard
      {...question}
      asks={t(`skills.ask.${did}`, { skill: titled(name) })}
      yes={t("skills.ask.yes")}
      no={t("skills.ask.no")}
      final={did === "retire"}
    >
      {did === "retire" ? (
        <Part label={t("skills.what")} now={seen(skill.was_description)} before={null} />
      ) : (
        <>
          {called && called !== name && (
            <Part label={t("skills.ask.called")} now={titled(called)} before={titled(name)} />
          )}
          {differs(description, skill.was_description) && (
            <Part label={t("skills.what")} now={seen(description)} before={old ? seen(skill.was_description) : null} />
          )}
          {differs(text, skill.was_text) && (
            <Part label={t("skills.steps")} now={lines(text)} before={old ? lines(skill.was_text) : null} />
          )}
          {Object.entries(files).map(([path, now]) => (
            <Part key={path} label={seen(path)} now={lines(now)} before={lines(skill.was_files[path] ?? "") || null} />
          ))}
          {needs.length > 0 && <p>{t("skills.needs", { needs: needsWords(needs) })}</p>}
          {!old && <p className="text-muted-foreground">{t("skills.ask.all")}</p>}
        </>
      )}
    </QuestionCard>
  );
}
