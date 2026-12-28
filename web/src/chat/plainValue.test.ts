import { expect, it } from "vitest";
import { plainValues } from "./plainValue";

const value = (name: string, text: string, own = false) => ({ name, value: text, own, guessed: false });
const read = (...values: ReturnType<typeof value>[]) =>
  plainValues(values, "Europe/Berlin").map(({ name, value: text }) => `${name}: ${text}`);

it("says a start and an end on one day as one line, in the clock they were written in", () => {
  expect(read(value("Title", "Dentist"), value("Start", "2026-03-04T15:15"), value("End", "2026-03-04T16:00"))).toEqual(
    ["Title: Dentist", expect.stringMatching(/^When: Wed\w* 4 Mar\w*(?: 2026)?, 15:15 to 16:00$/)],
  );
});

it("keeps both ends when they are on two days, and moves a time with an offset into the person's zone", () => {
  const [start, end] = read(value("Start", "2026-03-04T23:30:00Z"), value("End", "2026-03-05T23:30:00Z"));
  expect(start).toMatch(/^Start: Thu\w* 5 Mar\w*(?: 2026)?, 00:30$/);
  expect(end).toMatch(/^End: Fri\w* 6 Mar\w*(?: 2026)?, 00:30$/);
});

it("leaves every other text as it was sent, also one that only looks like a date", () => {
  const texts = ["2026-13-45", "4 March", "see 2026-03-04", "2026-03-04T15:15 or later", "15:15"];
  expect(read(...texts.map((text) => value("Text", text)))).toEqual(texts.map((text) => `Text: ${text}`));
});

it("keeps what is empty by its name and in hz's own word, below the rest", () => {
  const rows = plainValues([value("Due", "nothing", true), value("Note", "empty", true), value("Title", "A")], "UTC");
  expect(rows.map(({ name, value: text, own }) => [name, text, own])).toEqual([
    ["Title", "A", false],
    ["Due", "nothing", true],
    ["Note", "empty", true],
  ]);
});
