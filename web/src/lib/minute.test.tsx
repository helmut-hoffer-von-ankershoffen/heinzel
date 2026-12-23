import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useMinute } from "./minute";

beforeEach(() => {
  vi.useFakeTimers({ now: new Date("2026-12-22T11:00:29Z") });
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});
const seen = (visible: boolean) => {
  vi.spyOn(document, "visibilityState", "get").mockReturnValue(visible ? "visible" : "hidden");
  act(() => void document.dispatchEvent(new Event("visibilitychange")));
};
const shown = (page: { result: { current: Date } }) => page.result.current.toISOString().slice(11, 16);

it("changes at the full minute, with one timer however many times are shown", () => {
  const pages = Array.from({ length: 11 }, () => renderHook(useMinute));
  expect(vi.getTimerCount()).toBe(1);
  act(() => void vi.advanceTimersByTime(30_999));
  expect(pages.map(shown)).toEqual(Array(11).fill("11:00"));
  act(() => void vi.advanceTimersByTime(1));
  expect(pages.map(shown)).toEqual(Array(11).fill("11:01"));
  expect(vi.getTimerCount()).toBe(1);
  for (const page of pages) page.unmount();
  expect(vi.getTimerCount()).toBe(0);
});

it("rests while the page is hidden and is right as soon as it is seen again", () => {
  const page = renderHook(useMinute);
  seen(false);
  expect(vi.getTimerCount()).toBe(0);
  vi.setSystemTime(new Date("2026-12-22T11:42:10Z"));
  seen(true);
  expect(shown(page)).toBe("11:42");
  expect(vi.getTimerCount()).toBe(1);
  page.unmount();
});

it("is right within seconds after a sleep or a new clock, though the page was never hidden", () => {
  const page = renderHook(useMinute);
  act(() => void vi.advanceTimersByTime(3_000));
  vi.setSystemTime(new Date("2026-12-22T11:56:31Z")); // timers stood still, the clock went on
  act(() => void vi.advanceTimersByTime(5_000));
  expect(shown(page)).toBe("11:56");
  vi.setSystemTime(new Date("2026-12-22T09:15:10Z"));
  act(() => void vi.advanceTimersByTime(5_000));
  expect(shown(page)).toBe("09:15");
  page.unmount();
});
