import { describe, expect, it } from "vitest";
import { growingText, pieces } from "./growingText";

const TABLE = "The week:\n\n| Day | Who |\n| --- | --- |\n| Monday | Ada |\n| Tuesday | Ben |\n\nThat is all.";

describe("an answer while it is written", () => {
  it.each([
    ["plain words", "plain words"],
    ["It takes **an ho", "It takes **an ho**"],
    ["It takes **", "It takes"],
    ["It takes **an hour**", "It takes **an hour**"],
    ["run `hz sy", "run `hz sy`"],
    ["a *little* and **mo", "a *little* and **mo**"],
    ["2 * 3 is 6", "2 * 3 is 6"],
    ["from [Good Pl", "from Good Pl"],
    ["from [Good Plain](https://exa", "from Good Plain"],
    ["from [Good Plain](https://example.org/a) and", "from [Good Plain](https://example.org/a) and"],
    ["see [1] there", "see [1] there"],
    ["a line\n-", "a line"],
    ["a line\n---", "a line"],
    ["a list:\n- one\n- ", "a list:\n- one"],
    ["a list:\n- [", "a list:"],
    ["text\n#", "text"],
    ["text\n``", "text"],
    ["1", ""],
  ])("shows %j as %j", (said, shown) => expect(growingText(said)).toBe(shown));

  it("draws a table from its second line on, and only by whole rows", () => {
    const seen = new Set<string>();
    for (let end = 1; end <= TABLE.length; end++) seen.add(growingText(TABLE.slice(0, end)));
    const drawn = [...seen].filter((one) => one.includes("|"));
    for (const one of drawn) {
      const rows = one.split("\n").filter((line) => line.startsWith("|"));
      expect(rows.length).toBeGreaterThan(1);
      for (const row of rows) expect(row).toMatch(/\|$/);
    }
    expect(growingText(TABLE)).toBe(TABLE);
  });

  it("leaves code as it is typed, signs and all", () => {
    expect(growingText("```py\nx = a * b\ny = **k")).toBe("```py\nx = a * b\ny = **k");
    expect(growingText("```py\nx = 1\n``")).toBe("```py\nx = 1\n");
    expect(growingText("```py\nx = 1\n```\nand **mo")).toBe("```py\nx = 1\n```\nand **mo**");
  });

  it("never takes back a word that was shown", () => {
    const words = (text: string) => text.replace(/[^\p{L}\p{N}]+/gu, " ").trim();
    const text =
      "## Cake\n\nIt takes **an hour**, says [the book](https://example.org/x).\n\n1. Halve `them`\n2. *Bake*";
    let before = "";
    for (let end = 1; end <= text.length; end++) {
      const now = words(growingText(text.slice(0, end)));
      if (!text.slice(0, end).includes("](")) expect(now.startsWith(before)).toBe(true);
      before = now;
    }
  });
});

it("cuts a text only where Markdown begins anew, and loses nothing of it", () => {
  const text = "One.\n\n- a\n\n  still a\n\n- b\n\nTwo.\n\n```sh\nls\n\nHello\n```\n\n## Three\n\n| a |\n| - |\n| 1 |";
  const found = pieces(text);
  expect(found.join("\n")).toBe(text);
  expect(found.map((one) => one.trim().split("\n")[0])).toEqual(["One.", "Two.", "## Three"]);
});
