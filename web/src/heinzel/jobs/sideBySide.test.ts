import { expect, it } from "vitest";
import { type Piece, sideBySide } from "./sideBySide";

const marked = (pieces: Piece[] | undefined) => pieces?.filter(({ only }) => only).map(({ words }) => words);
const whole = (pieces: Piece[] | undefined) => pieces?.map(({ words }) => words).join("");
const TASK = "Check my email and all my calendars, including the family calendar. Keep it brief.";

it.each([
  [
    "a new sentence",
    "Check my email and all my calendars, including the family calendar. Leave out newsletters. Keep it brief.",
    [],
    ["Leave out newsletters."],
  ],
  [
    "a calendar that fell out",
    "Check my email and all my calendars, Keep it brief.",
    ["including the family calendar."],
    [],
  ],
  ["one word for another", TASK.replace("brief", "short"), ["brief."], ["short."]],
  ["nothing", TASK, [], []],
])("marks what is new and what is gone: %s", (_, now, gone, fresh) => {
  const both = sideBySide(TASK, now);
  expect(marked(both?.was)).toEqual(gone);
  expect(marked(both?.now)).toEqual(fresh);
  expect([whole(both?.was), whole(both?.now)]).toEqual([TASK, now]);
});

it("keeps every character, line breaks too", () => {
  const now = "Look at my mail.\n\n- first the bank\n- then the rest";
  expect(whole(sideBySide("Look at my mail.\n\n- first the school\n- then the rest", now)?.now)).toBe(now);
});

it("takes a text with very many spaces, as a model may write one", () => {
  const both = sideBySide(TASK, `${TASK}${" ".repeat(100_000)}`);
  expect([marked(both?.was), marked(both?.now), whole(both?.now)]).toEqual([[], [], TASK]);
});

it("marks nothing where the job is another one altogether", () => {
  expect(sideBySide(TASK, "Say what time it is, every hour, and nothing else at all, please.")).toBeNull();
});
