// i18n.ts spreads the files of messages/ into one object. A key in two of them shows the later text in both places, and
// neither the compiler nor a test of one area says so.
import { readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";

const MESSAGES = join(__dirname, "..", "messages");

it("has each message key in one file only", async () => {
  const files = readdirSync(MESSAGES).filter((name) => name.endsWith(".ts") && !name.endsWith(".test.ts"));
  const homes = new Map<string, string[]>();
  for (const file of files) {
    const areas = Object.values((await import(join(MESSAGES, file))) as Record<string, object>);
    for (const key of areas.flatMap((area) => Object.keys(area))) homes.set(key, [...(homes.get(key) ?? []), file]);
  }
  expect(homes.size).toBeGreaterThan(1000);
  expect([...homes].filter(([, where]) => where.length > 1)).toEqual([]);
});
