import { expect, it } from "vitest";
import { titleOf } from "./title";

// The server cuts a title the same way (tests/unit/modules/suggest_test.py): what is shown is what the issue gets.
it("takes the first sentence, at most 80 letters, cut between words", () => {
  expect(titleOf("Show the seconds. I count them.")).toBe("Show the seconds");
  expect(titleOf("  Why  is this\there? It is old.")).toBe("Why is this here?");
  expect(titleOf("A line\nand another")).toBe("A line");
  expect(titleOf("Version 1.4 is missing here")).toBe("Version 1.4 is missing here");
  expect(titleOf("Größer, bitte!")).toBe("Größer, bitte!");
  const long = titleOf(`${"word ".repeat(40)}end.`);
  expect(long).toMatch(/word…$/);
  expect(long.length).toBeLessThanOrEqual(80);
  expect(titleOf("x".repeat(200))).toBe(`${"x".repeat(79)}…`);
  expect(titleOf("🙂 ?!")).toBe("");
});
