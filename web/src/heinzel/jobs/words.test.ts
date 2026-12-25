import { expect, it } from "vitest";
import { asLine, plainTyping, readWords, seen, shortFolder } from "./words";

it.each([
  ["git status --short", ["git", "status", "--short"]],
  ['git log --since "1 day ago"', ["git", "log", "--since", "1 day ago"]],
  ["  ls   -l  ", ["ls", "-l"]],
  ["grep 'a|b' notes.txt", ["grep", "a|b", "notes.txt"]],
  ['say "it\'s \\"fine\\""', ["say", 'it\'s "fine"']],
  ["cat my\\ notes.txt", ["cat", "my notes.txt"]],
  ['--name="two words"', ["--name=two words"]],
])("reads %s as separate words", (line, words) => {
  expect(readWords(line)).toEqual({ words, problem: null, literal: false });
});

it.each([
  "ls | wc",
  "ls > out",
  "sort < in",
  "a; b",
  "a && b",
  "echo $(id)",
  "echo `id`",
  'echo "$(id)"',
  'echo "`id`"',
])("refuses %s: no shell reads it", (line) =>
  expect(readWords(line)).toEqual({ words: [], problem: "shell", literal: false }),
);

it("says what else is wrong, and what stays as it is typed", () => {
  expect(readWords('say "open').problem).toBe("quote");
  expect(readWords('say ""').problem).toBe("empty");
  expect(readWords("ls *.md")).toEqual({ words: ["ls", "*.md"], problem: null, literal: true });
  expect(readWords("ls ~/notes").literal).toBe(true);
  expect(readWords("ls $HOME").literal).toBe(true);
  expect(readWords("ls '*.md'").literal).toBe(false);
});

it("writes any words back so that they are read as the same words", () => {
  const pieces = ["a", " ", '"', "'", "\\", "$", "`", "|", "(", "*", "~", ";", "ü", "-"];
  for (let seed = 1; seed < 3000; seed += 1) {
    let rest = seed * 7919;
    const words = [0, 1, 2].map(() => {
      let word = "";
      for (let length = 1 + (rest % 4); length > 0; length -= 1) {
        rest = (rest * 48271 + 11) % 2147483647;
        word += pieces[rest % pieces.length];
      }
      return word;
    });
    expect(readWords(asLine(words)).words).toEqual(words);
  }
});

it("writes out what nobody would see, and undoes a phone's typing", () => {
  expect(seen("rm\u202egnp.exe")).toBe("rm\\u{202e}gnp.exe");
  expect(seen("a\u00a0b\u200bc")).toBe("a\\u{a0}b\\u{200b}c");
  expect(seen("Grüße 1 Tag")).toBe("Grüße 1 Tag");
  expect(plainTyping("git log \u2014since \u201c1 day\u201d")).toBe('git log --since "1 day"');
});

it("shortens a folder only below the person's own home", () => {
  expect(shortFolder("/Users/ada/blog", "/Users/ada")).toBe("~/blog");
  expect(shortFolder("/Users/adam/blog", "/Users/ada")).toBe("/Users/adam/blog");
  expect(shortFolder("/srv/blog", undefined)).toBe("/srv/blog");
});
