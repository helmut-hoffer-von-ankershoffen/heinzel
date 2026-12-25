// "Anton should only come every two hours", said to Pip: a card with how Anton is and would be, one press, and Undo
// (ADR 0198). Everything in here is made up.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";
import { posted, renderPage } from "@/test/heinzelPage";
import { ask, heinzelJobs, job, pip } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { JobAsks } from "./JobAsks";
import type { HeinzelAsk, HeinzelJobs, JobWhen } from "./types";

const anton = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAX";
const often = (every: number, first: string | null = null, last: string | null = null): JobWhen => ({
  times: [],
  days: [],
  every_minutes: every,
  first,
  last,
});
const clock = job({ job_id: "job-time", title: "The time", task: "Say what time it is.", when: often(60) });
const wish = (other: Partial<NonNullable<HeinzelAsk["other"]>>, more: Partial<HeinzelAsk> = {}): HeinzelAsk =>
  ask({
    access: null,
    why: "",
    other: { session_id: anton, name: "Anton", job: null, job_id: null, state: null, ...other },
    touches: [clock],
    ...more,
  });
const slower = (more: Partial<HeinzelAsk> = {}) =>
  wish({ job: { ...clock, when: often(120, "08:00", "22:00") }, job_id: clock.job_id }, { was: clock, ...more });

/** hz: the open question, and what a press on it does to Anton. */
function hz(open: HeinzelAsk, changed: object | null, more: Record<string, unknown> = {}) {
  let now: HeinzelJobs = heinzelJobs({ asks: [open] });
  const change = {
    change_id: "change-9",
    at: "2026-03-04T06:25:00Z",
    by: "person",
    asked: true,
    after_reading: false,
    why: "",
    turn_id: null,
    kind: "changed",
    job_id: clock.job_id,
    title: clock.title,
    line: "“The time”: runs every 2 hours from 08:00 to 22:00",
    parts: [{ what: "when", was: "every hour", now: "every 2 hours from 08:00 to 22:00" }],
    undoes: [],
    undone: false,
    undo: { also: [], result: [{ what: "when", was: "every 2 hours from 08:00 to 22:00", now: "every hour" }] },
    no_undo: "",
  };
  const { calls } = mockApi({
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": () => {
      now = heinzelJobs();
      return { ...now, created: null, changed };
    },
    "/api/heinzel/changes": { session_id: anton, changes: [change], more: false },
    "/api/heinzel/undo-change": { session_id: anton, changes: [{ ...change, undone: true, undo: null }], more: false },
    ...more,
  });
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  return calls;
}
const did = { session_id: anton, name: "Anton", changes: ["change-9"], retired: false };

beforeEach(() => sessionStorage.setItem("hz.token", "test-token"));

it("says how often Anton would come and how often he comes, and one press changes him, with Undo", async () => {
  const calls = hz(slower(), did);
  const card = await screen.findByRole("region", { name: "Anton: every 2 hours from 08:00 to 22:00" });
  expect(card).toHaveTextContent("Until now: every hour, on the hour, day and night.");
  await expectAccessible(card);
  await userEvent.click(within(card).getByRole("button", { name: "Change Anton" }));
  expect(await screen.findByText("Saved")).toBeVisible();
  expect(await posted(calls, "/heinzel/answer-ask")[0]?.json()).toMatchObject({ session_id: pip, yes: true });
  expect(await screen.findByText("Anton, “The time”: runs every 2 hours from 08:00 to 22:00.")).toBeVisible();
  const open = screen.getByRole("link", { name: "Open Anton" });
  expect(open).toHaveAttribute("href", `/heinzel/${anton}`);
  expect(open).toHaveTextContent("Open Anton"); // words, not an arrow that leaves the person guessing
  await userEvent.click(screen.getByRole("button", { name: /^Undo/ }));
  expect(await screen.findByText("Undone")).toBeVisible();
  expect(await posted(calls, "/undo-change")[0]?.json()).toMatchObject({ session_id: anton, change_id: "change-9" });
});

it("shows other words beside those of today", async () => {
  const task = "Say what time it is, in Latin.";
  hz(wish({ job: { ...clock, task }, job_id: clock.job_id }, { was: clock }), did);
  const card = await screen.findByRole("region", { name: "Change Anton?" });
  expect(within(card).getByRole("region", { name: "What it does" })).toHaveTextContent(task);
  expect(card).toHaveTextContent("Everything else about it stays as it is.");
});

it.each([
  ["pause", "Pause Anton?", "This stops", "Pause Anton"],
  ["resume", "Start Anton again?", "This goes on", "Start Anton again"],
] as const)("asks before it lets Anton %s", async (state, title, label, yes) => {
  hz(wish({ state }), did);
  const card = await screen.findByRole("region", { name: title });
  expect(within(card).getByRole("region", { name: label })).toHaveTextContent("Every hour, on the hour, day and night");
  await userEvent.click(within(card).getByRole("button", { name: yes }));
  expect(await screen.findByText("Saved")).toBeVisible();
});

it("retires Anton on a red card, and brings him back with one press", async () => {
  const calls = hz(wish({ state: "retire" }), { ...did, changes: [], retired: true }, { "/api/heinzel/restore": {} });
  const card = await screen.findByRole("region", { name: "Retire Anton?" });
  expect(card).toHaveClass("border-bad");
  expect(card).toHaveTextContent("you can bring it back");
  await userEvent.click(within(card).getByRole("button", { name: "Retire Anton" }));
  expect(await screen.findByText("Anton is retired.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Undo" }));
  expect(await screen.findByText("Anton is back. Its jobs stay paused until you start them.")).toBeVisible();
  await waitFor(() => expect(posted(calls, "/heinzel/restore")).toHaveLength(1));
});

it("has only the no where a yes would do nothing any more", async () => {
  const problem = "Anton is like this already, so nothing would change.";
  hz(slower({ problem }), null);
  const card = await screen.findByRole("region", { name: /^Anton/ });
  expect(within(card).getByRole("alert")).toHaveTextContent(problem);
  expect(within(card).getAllByRole("button")).toHaveLength(1);
  await userEvent.click(within(card).getByRole("button", { name: "Not now" }));
  expect(await screen.findByText("All right. Nothing changed.")).toBeVisible();
});
