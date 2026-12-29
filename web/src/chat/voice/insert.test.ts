import { expect, it } from "vitest";
import { insertAt } from "./insert";
import { pcm } from "./record";

it.each([
  ["", 0, "Hello there.", "Hello there.", 12],
  ["Dear Ada,", 9, "thank you.", "Dear Ada, thank you.", 20],
  ["Dear Ada,\n", 10, "thank you.", "Dear Ada,\nthank you.", 20],
  ["before after", 6, "in between", "before in between after", 17],
  ["one two", 4, "and", "one and two", 7],
  ["Say (", 5, "yes", "Say (yes", 8],
  ["Come .", 4, "at five", "Come at five .", 12],
])("puts words into %j at %i", (text, at, words, whole, caret) => {
  expect(insertAt(text, at, words)).toEqual({ text: whole, caret });
});

it("makes 16-bit samples of every channel together, and no more than hz takes", () => {
  const bytes = pcm([Float32Array.of(1, 0, -1, 1), Float32Array.of(1, 0, -1, 1)], 3);
  expect([...new Int16Array(bytes.buffer)]).toEqual([32767, 0, -32767]);
  expect(pcm([], 5)).toHaveLength(0);
});
