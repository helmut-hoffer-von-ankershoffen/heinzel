// A rule in the sentence hz wrote for it (ADR 0264), in the language of the task it belongs to: nobody chooses one.
import type { JobWhen } from "@/heinzel/jobs/types";
import { seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";
import { type Language, languageOf } from "@/made-kit/words";

export type Rule = NonNullable<JobWhen["rule"]>;

/** The language somebody wrote these words in; where they don't tell, that of the browser. */
export const spokenIn = (words: string): Language => languageOf(words, navigator.language);

const capital = (words: string) => `${words.slice(0, 1).toUpperCase()}${words.slice(1)}`;

/** "When it is below 0 °C at home (until above 2 °C)", or the same in German. */
export function ruleWords(rule: Rule, task: string): string {
  return rule.said ? seen(capital(rule.said[spokenIn(task)])) : t("rule.unnamed");
}

/** hz's line for an entry of its own schedule names the rule in English: the same line in the language of the rest. */
export function lineWords({ line, rule }: { line: string; rule?: Rule | null }): string {
  const said = rule?.said;
  if (!said || !line.includes(said.en)) return seen(line);
  const own = line.replace(said.en, () => "");
  return spokenIn(own) === "de" ? seen(line.replace(said.en, () => said.de)) : seen(line);
}

/** What an entry on a trigger does, without when: enough to name it in a sentence. */
export function entryName({ line, rule }: { line: string; rule?: Rule | null }): string {
  const at = rule?.said ? line.indexOf(`, ${rule.said.en}`) : -1;
  return seen(at > 0 ? line.slice(0, at) : line);
}

/** One line of the expression, as deep as it stands. */
export type Line = { depth: number; text: string };

/** The expression that stands beside the sentence, two spaces for each step in. */
export const linesOf = (rule: Rule): Line[] =>
  (rule.said?.expression ?? "")
    .split("\n")
    .filter((line) => line.trim())
    .map((line) => ({ depth: (line.length - line.trimStart().length) / 2, text: line.trim() }));

/** Whether a NOT stands before the comparison of this line, so that it counts when the comparison is not so. */
export const turned = (text: string): boolean => /^(?:AND |OR )?NOT /.test(text);
