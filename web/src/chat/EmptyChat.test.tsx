import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { EmptyChat, examplesFor } from "./EmptyChat";

const jobs = vi.hoisted(() => ({ now: {} as { data?: unknown; isError?: boolean } }));
vi.mock("@/heinzel/jobs/queries", () => ({ useHeinzelJobs: () => jobs.now }));

const reads = (...kinds: string[]) => ({
  data: { role: "", readable: kinds, sources: kinds.map((data) => ({ data, problem: "" })) },
});
const chat = <EmptyChat sessionId="s1" name="Pip" look={{}} onFace={() => {}} />;
const offered = () => screen.queryAllByRole("button").map((button) => button.textContent);

beforeEach(() => vi.useFakeTimers({ now: new Date(2026, 11, 1, 9) }));
afterEach(() => vi.useRealTimers());

const says = (has: string[], hour = 9) => examplesFor(has, hour).map((one) => one.says);

it("offers three things, and only what this hz can do", () => {
  expect(says([])).toEqual(["empty.bins", "empty.dinners", "empty.greeting"]);
  expect(says(["calendar"])).toEqual(["empty.today", "empty.bins", "empty.dinners"]);
  expect(says(["mail", "work-items"])).toEqual(["empty.mail", "empty.work", "empty.bins"]);
  expect(says(["calendar", "mail", "work-items"])).toEqual(["empty.today", "empty.mail", "empty.bins"]);
});

it("asks about tomorrow in the evening", () => {
  expect(says(["calendar"], 20)[0]).toBe("empty.tomorrow");
});

it("begins with the person's own things as soon as hz says what it can read", () => {
  jobs.now = {};
  const { rerender } = render(chat);
  expect(offered()).toEqual([]);
  jobs.now = reads("calendar");
  rerender(<EmptyChat sessionId="s1" name="Pip" look={{}} onFace={() => {}} />);
  expect(offered()[0]).toBe("What do I have on today?");
});

it("waits only a moment for that, and exchanges nothing afterwards", () => {
  jobs.now = {};
  const { rerender } = render(chat);
  act(() => void vi.advanceTimersByTime(600));
  const first = offered();
  expect(first).toHaveLength(3);
  jobs.now = reads("calendar", "mail");
  rerender(<EmptyChat sessionId="s1" name="Pip" look={{}} onFace={() => {}} />);
  expect(offered()).toEqual(first);
});
