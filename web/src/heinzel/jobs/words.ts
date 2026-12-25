// A command as separate words, the way hz hands it to the program (ADR 0194): no shell reads it. `readWords` reads the
// line a person types, `asLine` writes the words back so that each one can be told from the next.

/** What only a shell would act on, outside quotes. hz has no shell: who types it expects what will not happen. */
const SHELL = /[|<>;&`]/;
/** What a shell would fill in: a star, a variable, the home folder. hz hands it over as it is. */
const FILLED = /\*|\$[\w{]/;

export type Reading = {
  words: string[];
  problem: null | "shell" | "quote" | "empty";
  /** Something in it looks as if a shell would fill it in; it stays as it is typed. */
  literal: boolean;
};

/** The words of a typed line: spaces part them, quotes keep them together, a backslash takes the next character. */
export function readWords(line: string): Reading {
  const words: string[] = [];
  let word: string | null = null;
  let quote: string | null = null;
  let literal = false;
  const refused = (problem: NonNullable<Reading["problem"]>): Reading => ({ words: [], problem, literal: false });
  for (let at = 0; at < line.length; at += 1) {
    const char = line[at] as string;
    const next = line[at + 1];
    if (quote !== "'" && (char === "`" || (char === "$" && next === "("))) return refused("shell");
    if (quote) {
      if (char === quote) quote = null;
      else if (char === "\\" && quote === '"' && next !== undefined && '"\\$`'.includes(next)) {
        word += next;
        at += 1;
      } else word += char;
    } else if (char === '"' || char === "'") {
      quote = char;
      word ??= "";
    } else if (char === "\\" && next !== undefined) {
      word = (word ?? "") + next;
      at += 1;
    } else if (SHELL.test(char)) return refused("shell");
    else if (/\s/.test(char)) {
      if (word !== null) words.push(word);
      word = null;
    } else {
      literal ||= FILLED.test(char + (next ?? "")) || (char === "~" && word === null);
      word = (word ?? "") + char;
    }
  }
  if (quote) return refused("quote");
  if (word !== null) words.push(word);
  return words.includes("") ? refused("empty") : { words, problem: null, literal };
}

/** A phone's keyboard turns quotes and two dashes into the typographic ones, which no program knows. */
export const plainTyping = (text: string): string =>
  text
    .replace(/[\u201c\u201d\u201e]/g, '"')
    .replace(/[\u2018\u2019\u201a]/g, "'")
    .replace(/\u2014/g, "--");

/** The same words as one line: a word that holds more than plain characters stands in quotes. */
export const asLine = (words: readonly string[]): string =>
  words
    .map((word) => (/^[\p{L}\p{N}_./:=@%+,#?{}-]+$/u.test(word) ? word : `"${word.replace(/["\\$`]/g, "\\$&")}"`))
    .join(" ");

/** Characters that draw nothing, or turn the reading direction round. */
const UNSEEN = /[\p{Cc}\p{Cf}\p{Co}\p{Zl}\p{Zp}\u00a0\u115f\u1160\u2000-\u200a\u202f\u205f\u3000\u3164\uffa0]/gu;

/** `text` with every character nobody would see written out, so that what is approved is what is read. */
export const seen = (text: string): string =>
  text.replace(UNSEEN, (char) => `\\u{${(char.codePointAt(0) ?? 0).toString(16)}}`);

/** `/Users/ada/blog` as `~/blog`; another folder as it is. */
export function shortFolder(folder: string, home: string | undefined): string {
  if (!home || home === "/") return folder;
  if (folder === home) return "~";
  return folder.startsWith(`${home}/`) ? `~${folder.slice(home.length)}` : folder;
}
