import { expect, it, vi } from "vitest";
import { whoseClock } from "./WhoseClock";

vi.mock("@/api/queries", () => ({ usePlaces: () => ({}) }));

const WINTER = new Date("2026-12-28T09:10:00Z");

it("says whose clock a time that repeats goes by, only where both show another time", () => {
  expect(whoseClock("Europe/Madrid", "Europe/Lisbon", WINTER)).toBe(
    "These times are on the workspace's clock, 1 h ahead of yours.",
  );
  expect(whoseClock("Europe/Lisbon", "Asia/Kolkata", WINTER)).toBe(
    "These times are on the workspace's clock, 5 h 30 min behind yours.",
  );
  expect(whoseClock("Europe/Lisbon", "Europe/London", WINTER)).toBeNull();
});

it("looks at the moment itself: summer time comes to one of two places alone", () => {
  expect(whoseClock("Europe/Berlin", "Africa/Tunis", WINTER)).toBeNull();
  expect(whoseClock("Europe/Berlin", "Africa/Tunis", new Date("2027-03-29T09:00:00Z"))).toMatch(/1 h ahead/);
});

it("says nothing where a clock isn't known, as on an older hz", () => {
  expect(whoseClock(undefined, "Europe/Lisbon", WINTER)).toBeNull();
  expect(whoseClock("Europe/Madrid", "", WINTER)).toBeNull();
  expect(whoseClock("Nowhere/Town", "Europe/Lisbon", WINTER)).toBeNull();
});
