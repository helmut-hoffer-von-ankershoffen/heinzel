// Every text has a name of its own: with two of one name the later file wins, and a page far away says something else.
import { expect, it } from "vitest";

const files = import.meta.glob<Record<string, Record<string, string>>>("./*.ts", { eager: true });

it("gives no name to two texts", () => {
  const names = Object.values(files).flatMap((file) => Object.values(file).flatMap((texts) => Object.keys(texts)));
  expect(names.length).toBeGreaterThan(1000);
  expect(names.filter((name, at) => names.indexOf(name) !== at)).toEqual([]);
});
