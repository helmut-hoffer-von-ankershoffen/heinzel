// The questions about a Heinzel's own words (ADR 0194, 0198), which it asks once it has read what a stranger may have
// written: what would be new, beside what stands today, word for word and never folded, because the yes covers all of it.
import { useId } from "react";
import { t } from "@/i18n";
import { QuestionCard, type QuestionProps } from "./QuestionCard";
import type { HeinzelJob } from "./types";
import { whenWords } from "./when";
import { lines, seen } from "./words";

/** Each part of a job in words, in the order a person asks for them. */
const PARTS: readonly { part: "task" | "when" | "title" | "tell" | "today"; words: (job: HeinzelJob) => string }[] = [
  { part: "task", words: ({ task }) => lines(task) },
  { part: "when", words: ({ when }) => whenWords(when) },
  { part: "title", words: ({ title }) => seen(title) },
  { part: "tell", words: ({ tell }) => t(`jobs.new.tell.${tell}`, { place: "" }) },
  { part: "today", words: ({ today }) => t(today ? "jobs.other.today.yes" : "jobs.other.today.no") },
];

/** One thing as it is or would be, and below it as it was. */
export function Part({ label, now, before }: { label: string; now: string; before: string | null }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex min-w-0 flex-col gap-1">
      <h4 id={id} className="text-xs font-medium text-muted-foreground">
        {label}
      </h4>
      <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{now}</p>
      {before !== null && (
        <p className="whitespace-pre-wrap border-l-2 border-border pl-3 text-muted-foreground [overflow-wrap:anywhere]">
          {t("jobs.other.before", { words: before })}
        </p>
      )}
    </section>
  );
}

export function JobAsk({ job, ...question }: QuestionProps & { job: HeinzelJob }) {
  const { was } = question.ask;
  const changed = was ? PARTS.filter(({ words }) => words(job) !== words(was)) : [];
  // With nothing to compare with, the whole job stands there.
  const shown = changed.length > 0 ? changed : PARTS;
  return (
    <QuestionCard
      {...question}
      asks={t("jobs.other.asks", { name: question.name, title: seen((was ?? job).title) })}
      yes={t("jobs.other.yes")}
      no={t("jobs.other.no")}
    >
      {shown.map(({ part, words }) => (
        <Part
          key={part}
          label={t(`jobs.other.${part}`)}
          now={words(job)}
          before={was && changed.length > 0 ? words(was) : null}
        />
      ))}
      {shown.length < PARTS.length && <p className="text-muted-foreground">{t("jobs.other.rest")}</p>}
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
