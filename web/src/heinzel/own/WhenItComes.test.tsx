// Jobs and own schedule in one list: a reminder is never said to be missing because it is kept in the other one.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { renderPage } from "@/test/heinzelPage";
import { heinzelJobs, pip, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import type { OwnTime } from "./queries";
import { comings, WhenItComes } from "./WhenItComes";

const NONE = /^Nothing planned/;
const reminder: OwnTime = {
  ...{ entry_id: "own-choir", line: "Reminds you of the plan, every Wednesday at 18:00", prompt: "Remind them." },
  ...{ state: "on", next_at: "2026-03-04T17:00:00Z", done: 0, by_person: false, after_reading: false, standing: false },
  ...{ with_sound: false, rule: null, can_switch: false, runs_on: null },
};
const nightly: OwnTime = {
  ...{ ...reminder, entry_id: "own-hz-tidy", line: "Tidies its notes, every day at 03:10", standing: true },
  next_at: "2026-03-04T02:10:00Z",
};

function show(entries: OwnTime[] | object, jobs: object = heinzelJobs()) {
  const onOpen = vi.fn();
  mockApi({
    "/api/heinzel/jobs": jobs,
    "/api/heinzel/own-schedule": Array.isArray(entries) ? { session_id: pip, entries, today: 0, a_day: 48 } : entries,
  });
  return { onOpen, ...renderPage(<WhenItComes sessionId={pip} onOpen={onOpen} />) };
}

it("shows a reminder of its own schedule where there is no job", async () => {
  const { onOpen, container } = show([reminder]);
  const row = await screen.findByRole("button", { name: /^Reminds you of the plan/ });
  expect(row).toHaveTextContent("Next on 4 March at 18:00");
  expect(screen.queryByText(NONE)).toBeNull();
  await userEvent.click(row);
  expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ kind: "own", id: "own-choir" }));
  await expectAccessible(container);
});

it("puts both in one list, the nightly tidying last although it comes first", async () => {
  const late = { ...view(), next_run: "2026-03-09T07:00:00Z" };
  show([nightly, reminder], heinzelJobs({ jobs: [late] }));
  await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(3));
  const rows = screen.getAllByRole("listitem").map(({ textContent }) => textContent);
  expect(rows[0]).toMatch(/^Reminds you/);
  expect(rows[1]).toContain(late.job.title);
  expect(rows[2]).toMatch(/^Tidies its notes/);
});

it("orders by the moment, however its zone is written, and puts what has no time after it", () => {
  const entry = (entry_id: string, next_at: string | null): OwnTime => ({ ...reminder, entry_id, next_at });
  const entries = [
    entry("none", null),
    entry("half past six", "2026-12-30T17:30:00Z"),
    entry("six", "2026-12-30T18:00:00+01:00"),
    entry("none either", null),
  ];
  expect(comings([], entries, "Europe/Berlin").map(({ id }) => id)).toEqual([
    "six",
    "half past six",
    "none",
    "none either",
  ]);
});

it("says that nothing is set only when both are empty", async () => {
  show([]);
  expect(await screen.findByText(NONE)).toBeVisible();
});

it("says what could not be read, and not that nothing is set", async () => {
  show({ status: 500, body: { error: "It broke." } });
  expect(await screen.findByRole("alert")).toHaveTextContent("Not all of it could be read.");
  expect(screen.queryByText(NONE)).toBeNull();
});

it("asks for both again with one press when neither could be read", async () => {
  const broken = { status: 500, body: { error: "It broke." } };
  let works = false;
  mockApi({
    "/api/heinzel/jobs": () => (works ? heinzelJobs({ jobs: [view()] }) : broken),
    "/api/heinzel/own-schedule": () => (works ? { session_id: pip, entries: [reminder], today: 0, a_day: 48 } : broken),
  });
  renderPage(<WhenItComes sessionId={pip} onOpen={() => {}} />);
  const again = await screen.findByRole("button", { name: "Try again" });
  works = true;
  await userEvent.click(again);
  await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(2));
  expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
});
