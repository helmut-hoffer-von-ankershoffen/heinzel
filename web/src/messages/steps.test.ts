import { expect, it } from "vitest";
import { stepsInGerman } from "../i18nGerman";
import { type StepsKey, steps } from "./steps";

const named = (text: string) => [...text.matchAll(/\{\w+\}/g)].map(([name]) => name).sort();

it("says everything in both languages, with the same things filled in", () => {
  const keys = Object.keys(steps) as StepsKey[];
  expect(Object.keys(stepsInGerman).sort()).toEqual([...keys].sort());
  for (const key of keys) {
    expect(stepsInGerman[key].trim(), key).not.toBe("");
    expect(named(stepsInGerman[key]), key).toEqual(named(steps[key]));
  }
});
