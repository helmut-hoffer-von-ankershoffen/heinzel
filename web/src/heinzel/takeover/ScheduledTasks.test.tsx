import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { posted, renderPage, sessionId } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";
import { ScheduledTasks } from "./ScheduledTasks";

const larch = {
  key: "a".repeat(16),
  source: "code",
  title: "Larch watchdog",
  about: "",
  when: "every hour",
  on: true,
  sees: true,
  last_run: null,
  state: "found",
  proposed_by: "",
  session_id: null as string | null,
  heinzel: "",
  job_id: "",
  paused: false,
  changed: false,
  problem: "",
};
const trial = { ...larch, state: "trial", session_id: sessionId, heinzel: "Larch watchdog", job_id: "job-1" };
const plan = {
  task: { key: larch.key, title: larch.title, prompt: "Look at https://larch.org/status." },
  when: "every hour",
  job: { job_id: "job-1" },
  new_when: "every hour",
  same_times: true,
  needs: [
    { kind: "command", what: "curl", has: false, says: "In a job a command has no internet." },
    { kind: "web", what: "larch.org", has: true, says: "It opens public pages." },
  ],
  access: { may: [] },
  skill: "",
  heinzel: larch.title,
  limits: ["A run ends after 5 minutes."],
  problem: "",
  digest: "d".repeat(64),
};

afterEach(() => vi.useRealTimers());

it("shows what a task needs, takes it over with one press, and compares both", async () => {
  let row = larch;
  const { calls } = mockApi({
    "/api/heinzel/claude-tasks": () => ({ tasks: [row], problems: [] }),
    "/api/heinzel/claude-task": plan,
    "/api/heinzel/take-over": () => {
      row = trial as typeof larch;
      return { task: row, session_id: sessionId, job_id: "job-1" };
    },
    "/api/heinzel/compare-takeover": () => ({
      task: row,
      heinzel: [{ at: "2026-03-04T19:00:00Z", text: "The larch is well.", went: "", seconds: 3 }],
      claude: [{ at: "2026-03-04T19:00:00Z", text: "All fine with the larch.", went: "", seconds: 9 }],
      problem: "",
    }),
  });
  renderPage(<ScheduledTasks />);
  expect(await screen.findByText("No Heinzel does it yet.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Look at it: Larch watchdog" }));
  expect(await screen.findByText("Look at https://larch.org/status.")).toBeVisible();
  const missing = screen.getByText("In a job a command has no internet.").closest("li") as HTMLElement;
  expect(within(missing).getByText("Missing")).toBeVisible();
  expect(screen.getByText("The Heinzel comes at the same times.")).toBeVisible();
  await expectAccessible(document.body);
  await userEvent.click(screen.getByRole("button", { name: "Take it over without what is missing" }));
  expect(await screen.findByText("On trial with Larch watchdog. Both run now.")).toBeVisible();
  expect(await posted(calls, "/heinzel/take-over")[0]?.json()).toEqual({ key: larch.key, digest: plan.digest });
  expect(await screen.findByText("The larch is well.")).toBeVisible();
  expect(screen.getByText("All fine with the larch.")).toBeVisible();
  expect(screen.getByText(/switch the old one off in Claude Desktop yourself/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "I switched the old one off" })).toBeNull();
  await expectAccessible(document.body);
});

it.each([
  ["looks again soon while the first run goes on", { text: "", went: "It is running now.", seconds: null }, 3],
  ["seldom once it has failed, for each look costs hz a lot", { text: "", went: "It broke.", seconds: 4 }, 0],
])("%s", async (_, run, again) => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const { calls } = mockApi({
    "/api/heinzel/claude-tasks": { tasks: [trial], problems: [] },
    "/api/heinzel/compare-takeover": {
      task: trial,
      heinzel: [{ at: "2026-03-04T19:00:00Z", ...run }],
      claude: [],
      problem: "It has no run hz can find.",
    },
  });
  renderPage(<ScheduledTasks />);
  fireEvent.click(await screen.findByRole("button", { name: "Compare: Larch watchdog" }));
  expect(await screen.findByText(new RegExp(run.went))).toBeVisible();
  const looks = () => calls.filter((each) => each.url.includes("compare-takeover")).length;
  const before = looks();
  await vi.advanceTimersByTimeAsync(10_000);
  if (again) expect(looks() - before).toBeGreaterThanOrEqual(again - 1);
  else expect(looks()).toBe(before);
});

it("puts an agent's suggestion away", async () => {
  let row = { ...larch, state: "proposed", proposed_by: "Birch" };
  const { calls } = mockApi({
    "/api/heinzel/claude-tasks": () => ({ tasks: [row], problems: [] }),
    "/api/heinzel/put-away-takeover": () => {
      row = { ...larch };
      return { tasks: [row], problems: [] };
    },
  });
  renderPage(<ScheduledTasks />);
  expect(await screen.findByText("“Birch” suggests that a Heinzel takes it over.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Put away: Larch watchdog" }));
  await waitFor(() => expect(screen.getByText("No Heinzel does it yet.")).toBeVisible());
  expect(await posted(calls, "/heinzel/put-away-takeover")[0]?.json()).toEqual({ key: larch.key });
});

it("asks the person where hz can't see that the old one is off", async () => {
  let row = { ...trial, source: "told", sees: false };
  mockApi({
    "/api/heinzel/claude-tasks": () => ({ tasks: [row], problems: [] }),
    "/api/heinzel/old-task-is-off": () => {
      row = { ...row, state: "moved", on: false };
      return row;
    },
  });
  renderPage(<ScheduledTasks />);
  await userEvent.click(await screen.findByRole("button", { name: "I switched the old one off" }));
  expect(await screen.findByText("Larch watchdog does it. The old one is off.")).toBeVisible();
});

it.each([
  ["hz can't read the Heinzel", { problem: "hz can't read the Heinzel that took this over now." }],
  ["its job is paused", { paused: true }],
])("doesn't say that both run or that the old one can go while %s", async (_, more) => {
  mockApi({ "/api/heinzel/claude-tasks": { tasks: [{ ...trial, ...more }], problems: [] } });
  renderPage(<ScheduledTasks />);
  expect(await screen.findByText("On trial with Larch watchdog.")).toBeVisible();
  expect(screen.queryByText(/Both run now/)).toBeNull();
  expect(screen.queryByText(/Happy with it/)).toBeNull();
});

it("doesn't say that the Heinzel does it while hz can't read the Heinzel, also once the old one is off", async () => {
  const unread = { ...trial, state: "moved", on: false, problem: "hz can't read the Heinzel that took this over now." };
  mockApi({ "/api/heinzel/claude-tasks": { tasks: [unread], problems: [] } });
  renderPage(<ScheduledTasks />);
  expect(await screen.findByText("Larch watchdog took it over. The old one is off.")).toBeVisible();
  expect(screen.queryByText(/Larch watchdog does it/)).toBeNull();
});

it("offers no press for a task that can't be a job, and says when there is none at all", async () => {
  let tasks = [larch];
  mockApi({
    "/api/heinzel/claude-tasks": () => ({ tasks, problems: [] }),
    "/api/heinzel/claude-task": { ...plan, job: null, needs: [], problem: "It runs on certain days of the month." },
  });
  const { unmount } = renderPage(<ScheduledTasks />);
  await userEvent.click(await screen.findByRole("button", { name: "Look at it: Larch watchdog" }));
  expect(await screen.findByText("It runs on certain days of the month.")).toBeVisible();
  expect(screen.queryByRole("button", { name: /Take it over/ })).toBeNull();
  unmount();
  tasks = [];
  renderPage(<ScheduledTasks />);
  expect(await screen.findByText("No scheduled tasks found on this Mac.")).toBeVisible();
});
