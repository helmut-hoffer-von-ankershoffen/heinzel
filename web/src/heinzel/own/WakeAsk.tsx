// The question whether a Heinzel may wake itself at a time (ADR 0206): it asks once it has heard words somebody else
// may have written. The yes covers all of it, so what it would do, when, and the words it wakes with stand there whole.
import { Part } from "@/heinzel/jobs/JobAsk";
import { QuestionCard, type QuestionProps } from "@/heinzel/jobs/QuestionCard";
import type { HeinzelAsk } from "@/heinzel/jobs/types";
import { lines, seen } from "@/heinzel/jobs/words";
import { AskedRule } from "@/heinzel/rule/ShowRule";
import { lineWords } from "@/heinzel/rule/words";
import { t } from "@/i18n";

type Wake = NonNullable<HeinzelAsk["wake"]>;

const PARTS: readonly {
  label: "own.ask.when" | "own.prompt" | "own.ask.tell" | "own.ask.runsOn";
  words: (wake: Wake) => string;
}[] = [
  { label: "own.ask.when", words: lineWords },
  { label: "own.prompt", words: ({ prompt }) => lines(prompt) },
  { label: "own.ask.tell", words: ({ tell }) => t(`jobs.new.tell.${tell}`, { place: "" }) },
  {
    label: "own.ask.runsOn",
    words: ({ runs_on, why_model }) => [runs_on, why_model && seen(why_model)].filter(Boolean).join(": "),
  },
];

export function WakeAsk({ wake, ...question }: QuestionProps & { wake: Wake }) {
  const today = wake.today ? { ...wake, ...wake.today } : null;
  return (
    <QuestionCard
      {...question}
      asks={t(today ? "own.ask.other" : "own.ask.new", { name: question.name })}
      yes={t(today ? "jobs.other.yes" : "jobs.day.yes")}
      no={t(today ? "jobs.other.no" : "own.ask.no")}
    >
      {PARTS.filter(({ words }) => words(wake) && (!today || words(today) !== words(wake))).map(({ label, words }) => (
        <Part
          key={label}
          label={t(label)}
          now={words(wake)}
          before={today && words(today)}
          chosen={label === "own.ask.runsOn"}
        />
      ))}
      {/* What stays as it is belongs to it all the same. */}
      {today && today.line === wake.line && <p className="text-muted-foreground">{lineWords(wake)}</p>}
      <AskedRule rule={wake.rule} />
    </QuestionCard>
  );
}
