import { expect, it } from "vitest";
import { when } from "./when";

const now = new Date(2026, 11, 26, 20, 0);
const at = (day: number, hour: number) => new Date(2026, 11, day, hour, 34).toISOString();

it("says the day of the week for what is near and the date for what is not, always on the 24-hour clock", () => {
  expect(when(at(26, 19), now)).toBe("Sat 19:34");
  expect(when(at(17, 19), now)).toBe("17 Dec, 19:34");
  expect(when(at(17, 0), now)).toBe("17 Dec, 00:34");
});

it("says nothing without a time", () => {
  expect(when(null, now)).toBeNull();
  expect(when("not a time", now)).toBeNull();
});
