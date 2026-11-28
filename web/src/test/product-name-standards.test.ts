// docs/BRANDING.md: Heinzelmännchen is the product, `hz` the command, a Heinzel one actor. The Updates pane and its
// dialogs name the product, never "Heinzel", and say `hz` only inside a command (r0d).
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";

const source = readFileSync(join(__dirname, "..", "messages", "runtime.ts"), "utf8");
const copy = [
  ...source.matchAll(/^\s*"((?:updates|autoUpdate|applySteps)\.[^"]+)":\s*"((?:[^"\\]|\\.)*)",?\s*$/gm),
].map((match) => [match[1] ?? "", match[2] ?? ""] as const);

it("names the product Heinzelmännchen in update copy and keeps hz only in commands", () => {
  expect(copy.length).toBeGreaterThan(20);
  for (const [key, text] of copy) {
    expect(text, key).not.toMatch(/\bHeinzel\b(?!s)/);
    expect(text.replace(/hz system [a-z -]+/g, ""), key).not.toMatch(/(?<![\w-])hz\b/);
  }
});
