// The examples a new Heinzel begins with: what they need is there, and what they say is what is set up.
import { expect, it } from "vitest";
import { examplesFor } from "./examples";
import type { Source } from "./jobs/types";

const calendar = {
  data: "calendar",
  provider: "larch",
  beside: [],
  accounts: [],
  others: [],
  problem: "",
  partly: "",
} as Source;
const said = (...args: Parameters<typeof examplesFor>) => examplesFor(...args).map(({ says }) => says);

it("names the calendar only where hz can read one, and then asks for it", () => {
  const [day] = examplesFor({ readable: ["calendar"], sources: [calendar] });
  expect(day).toMatchObject({ says: "Every morning at 7: what is on today", reads: "calendar" });
  for (const jobs of [
    undefined,
    { readable: [], sources: [] },
    { readable: ["calendar" as const], sources: [{ ...calendar, problem: "Signed out." }] },
  ]) {
    expect(said(jobs)).toHaveLength(3);
    expect(said(jobs).join()).not.toContain("what is on today");
  }
});

it("sets up the very time and days that it says", () => {
  expect(examplesFor().map(({ says, job }) => [says.split(":")[0], job.when.times, job.when.days])).toEqual([
    ["Every morning at 7", ["07:00"], []],
    ["Every Sunday at 18", ["18:00"], ["sun"]],
    ["Every Friday at 17", ["17:00"], ["fri"]],
  ]);
});
