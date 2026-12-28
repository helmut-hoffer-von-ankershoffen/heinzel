import { describe, expect, it } from "vitest";
import { costWords } from "./cost";

describe("the words of a cost", () => {
  it.each([
    [0.42, 0, "Cost about 42 cents"],
    [0.0036, 0.0036, "Worth less than 1 cent · your plan covers it"],
    [0, 0, "Cost less than 1 cent"],
    [12.346, 12.346, "Worth about $12.35 · your plan covers it"],
    [3, 1, "Cost about $2.00; your plan covered another about $1.00"],
  ])("%d, %d of it on a plan", (usd, covered, words) => {
    expect(costWords(usd, covered)).toBe(words);
  });
});
