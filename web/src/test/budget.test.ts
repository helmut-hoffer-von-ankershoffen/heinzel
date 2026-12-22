import { afterEach, expect, it, vi } from "vitest";
import { BUDGET_SECONDS, judge, startBudget } from "./budget";

afterEach(() => {
  vi.restoreAllMocks();
});

it("fails a test by the CPU time it used", () => {
  expect(() => judge("slow", BUDGET_SECONDS + 1, BUDGET_SECONDS + 1)).toThrow("Too slow: 21.0 s of CPU time");
});

it("names a test that only waited, and passes it", () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  judge("stalled", 0.1, BUDGET_SECONDS + 1);
  expect(warn).toHaveBeenCalledWith("stalled: 21.0 s of wall time with 0.1 s of CPU time");
});

it("measures real time under fake timers", () => {
  const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.useFakeTimers();
  const over = startBudget();
  vi.advanceTimersByTime((BUDGET_SECONDS + 1) * 1000);
  over("fake");
  vi.useRealTimers();
  expect(warn).not.toHaveBeenCalled();
});
