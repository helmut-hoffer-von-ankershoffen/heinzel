// One name for the service that runs schedules while the app is closed (owner decision o70a): people read
// "background service". "daemon" stays only in CLI command names (`hz system daemon …`) and in code identifiers.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(__dirname, "..");
const COMMAND = /hz system daemon[a-z -]*/g;
const WORD = /\bdaemons?\b/i;

const catalogues = import.meta.glob<Record<string, unknown>>("../messages/*.ts", { eager: true });

function strings(value: unknown, key: string): [string, string][] {
  if (typeof value === "string") return [[key, value]];
  if (value && typeof value === "object")
    return Object.entries(value).flatMap(([name, inner]) => strings(inner, key ? `${key}.${name}` : name));
  return [];
}

function sources(directory: string): string[] {
  return readdirSync(directory).flatMap((name) => {
    const path = join(directory, name);
    if (statSync(path).isDirectory()) return name === "api" || name === "test" ? [] : sources(path);
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

describe("background service copy", () => {
  it("never says daemon in a message, apart from hz system daemon commands", () => {
    const found = Object.entries(catalogues)
      .flatMap(([file, module]) => strings(module, file))
      .filter(([, value]) => WORD.test(value.replace(COMMAND, "")))
      .map(([key, value]) => `${key}: ${value}`);
    expect(found).toEqual([]);
  });

  it("never says daemon in text a component draws", () => {
    // Prose: a string literal with a space in it, a capitalised label, or JSX text; paths, keys and identifiers
    // are lower case without spaces.
    const literals = /"([^"\n]*)"|'([^'\n]*)'|`([^`\n]*)`|>([^<>{}\n]+)</g;
    const found = sources(SRC)
      .filter((file) => !file.includes(`${join("src", "messages")}`))
      .flatMap((file) =>
        readFileSync(file, "utf8")
          .split("\n")
          // Comments, and search keywords: someone who knows the CLI may still search Settings for "daemon".
          .filter((line) => !/^\s*(\/\/|\*|\/\*|keywords:)/.test(line))
          .flatMap((line) =>
            [...line.matchAll(literals)]
              .map((match) => (match[1] ?? match[2] ?? match[3] ?? match[4] ?? "").replace(COMMAND, ""))
              .filter((text) => (/\s/.test(text.trim()) || /^Daemons?$/.test(text)) && WORD.test(text))
              .map((text) => `${file}: ${text}`),
          ),
      );
    expect(found).toEqual([]);
  });
});
