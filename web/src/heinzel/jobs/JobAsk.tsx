// The questions about a Heinzel's own words (ADR 0194, 0198), which it asks once it has read what a stranger may have
// written: what would be new, beside what stands today, word for word and never folded, because the yes covers all of it.
import { useId } from "react";
import { AskedRule } from "@/heinzel/rule/ShowRule";
import { SkillNeeds } from "@/heinzel/skills/SkillNeeds";
import { t } from "@/i18n";
import { WhoseClock } from "@/place/WhoseClock";
import { JobCosts } from "./JobCosts";
import { QuestionCard, type QuestionProps } from "./QuestionCard";
import { setupWords } from "./SetupLines";
import { type Piece, sideBySide } from "./sideBySide";
import type { HeinzelJob } from "./types";
import { jobWhen } from "./when";
import { lines, seen } from "./words";

/** A model or an effort by name, as somebody chose it: "Opus 5.6 · High". */
export const chosenWords = (on: HeinzelJob["runs_on"] | undefined): string | null =>
  on ? [on.title || on.model, on.effort && t(`jobs.effort.${on.effort}`)].filter(Boolean).join(" · ") : null;

/** Each part of a job in words, in the order a person asks for them. */
const PARTS: readonly {
  part: "task" | "when" | "title" | "tell" | "with_sound" | "thinking" | "skill" | "setup" | "today";
  words: (job: HeinzelJob) => string;
}[] = [
  { part: "task", words: ({ task }) => lines(task) },
  { part: "when", words: (job) => jobWhen(job) },
  { part: "title", words: ({ title }) => seen(title) },
  { part: "tell", words: ({ tell }) => t(`jobs.new.tell.${tell}`, { place: "" }) },
  {
    part: "with_sound",
    words: ({ with_sound: on }) => t(on ? "jobs.other.with_sound.yes" : "jobs.other.with_sound.no"),
  },
  {
    part: "thinking",
    words: ({ thinking, runs_on }) => chosenWords(runs_on) ?? t(`jobs.field.thinking.${thinking ?? "auto"}`),
  },
  { part: "skill", words: ({ skill }) => (skill ? seen(skill) : t("jobs.field.skill.none")) },
  { part: "setup", words: ({ setup }) => setupWords(setup) || t("jobs.setup.none") },
  { part: "today", words: ({ today }) => t(today ? "jobs.other.today.yes" : "jobs.other.today.no") },
];

/** A text with the words marked that the other version does not have. */
const Marked = ({ pieces, as: Mark }: { pieces: readonly Piece[]; as: "ins" | "del" }) =>
  pieces.map(({ words, only }, index) =>
    only ? (
      <Mark
        // biome-ignore lint/suspicious/noArrayIndexKey: the pieces of one text, in their order
        key={index}
        className={Mark === "ins" ? "rounded-sm bg-accent font-medium no-underline" : "line-through"}
      >
        {words}
      </Mark>
    ) : (
      words
    ),
  );

/** One thing as it is or would be, and below it as it was. */
export function Part({ label, now, before }: { label: string; now: string; before: string | null }) {
  const id = useId();
  const both = before === null ? null : sideBySide(before, now);
  // Where nothing fell out, the text above holds all of the old one: saying so is shorter than the text once more.
  const onlyMore = both !== null && !both.was.some(({ only }) => only);
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-1">
      <h4 id={id} className="text-xs font-medium text-muted-foreground">
        {label}
      </h4>
      <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">
        {both ? <Marked pieces={both.now} as="ins" /> : now}
      </p>
      {onlyMore && <p className="text-muted-foreground">{t("jobs.other.onlyMore")}</p>}
      {before !== null && !onlyMore && (
        <p className="whitespace-pre-wrap border-l-2 border-border pl-3 text-muted-foreground [overflow-wrap:anywhere]">
          {t("jobs.other.before")} {both ? <Marked pieces={both.was} as="del" /> : before}
        </p>
      )}
    </section>
  );
}

/** What would be different about a job, each part beside how it is. */
export function JobParts({ job, was }: { job: HeinzelJob; was: HeinzelJob | null }) {
  const changed = was ? PARTS.filter(({ words }) => words(job) !== words(was)) : [];
  // With nothing to compare with, the whole job stands there.
  const whole = PARTS.filter(
    ({ part }) =>
      ((part !== "skill" && part !== "with_sound") || job[part]) && (part !== "setup" || setupWords(job.setup)),
  );
  const shown = changed.length > 0 ? changed : whole;
  return (
    <>
      {shown.map(({ part, words }) => (
        <Part
          key={part}
          label={t(`jobs.other.${part}`)}
          now={words(job)}
          before={was && changed.length > 0 ? words(was) : null}
        />
      ))}
      {shown.some(({ part }) => part === "when") && (
        <>
          <AskedRule rule={job.when.rule} />
          <WhoseClock />
        </>
      )}
      <SkillNeeds skill={job.skill} />
      {changed.length > 0 && changed.length < PARTS.length && (
        <p className="text-muted-foreground">{t("jobs.other.rest")}</p>
      )}
    </>
  );
}

export function JobAsk({ job, ...question }: QuestionProps & { job: HeinzelJob }) {
  const { was } = question.ask;
  return (
    <QuestionCard
      {...question}
      asks={t("jobs.other.asks", { name: question.name, title: seen((was ?? job).title) })}
      yes={t("jobs.other.yes")}
      no={t("jobs.other.no")}
    >
      <JobParts job={job} was={was} />
      <JobCosts sessionId={question.ask.session_id} job={job} was={was} />
    </QuestionCard>
  );
}

/** What it is there for, as it would be. */
export function RoleAsk({ words, ...question }: QuestionProps & { words: string }) {
  const was = question.ask.was_role;
  return (
    <QuestionCard
      {...question}
      asks={t("role.asks", { name: question.name })}
      yes={t("jobs.other.yes")}
      no={t("jobs.other.no")}
    >
      <Part label={t("changes.part.role")} now={lines(words)} before={was ? lines(was) : null} />
    </QuestionCard>
  );
}
