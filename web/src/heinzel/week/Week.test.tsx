// The next seven days of all Heinzels: by day and time, who and what, the paused ones marked, each line to its job.
import { act, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { keys } from "@/api/keys";
import { shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const karl = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const at = (day: number, time: string) => `2026-12-${day}T${time}:00+01:00`;
const row = (more: object) => ({
  ...{ session_id: helmi, name: "Helmi", kind: "job", id: "job-day", title: "What is on today", day: "2026-12-26" },
  ...{ first: at(26, "09:00"), last: at(26, "09:00"), times: 1, state: "on", standing: false },
  ...more,
});
const neighbour = {
  ...{ id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAH", name: "Lotte", workspace: "larch", connection: `ws-${"0".repeat(32)}` },
  ...{ role: "", look: null, mood: "", because: "", tags: [], follows: [], page: "", there: true, heard: null },
  jobs: [{ title: "Noon job", runs: "daily at 12:00" }],
  ...{ home: "https://larch.example.ts.net", path: "/heinzel/hz-01ARZ3NDEKTSV4RRFFQ69G5FAH", as_of: at(26, "08:00") },
};
const show = (rows: object[], more: object = {}) => {
  mockApi({
    ...shell,
    "/api/heinzel/coming": { zone: "Europe/Berlin", until: at(31, "23:59"), service: true, rows, ...more },
    "/api/heinzel/neighbours": { heinzels: [neighbour] },
  });
  return renderAt("/heinzel/week");
};

beforeEach(() => vi.useFakeTimers({ now: new Date(at(26, "08:00")), toFake: ["Date"] }));
afterEach(() => vi.useRealTimers());

it("says for each day who does what and when, and leads to that job", async () => {
  const { container } = show([
    row({}),
    row({
      session_id: karl,
      name: "Karl",
      kind: "own",
      id: "own-1",
      title: "Waters the garden",
      first: at(26, "18:00"),
    }),
    row({ day: "2026-12-27", first: at(27, "00:00"), last: at(27, "23:50"), times: 144, title: "Looks for mail" }),
    row({ day: "2026-12-28", first: at(28, "09:00"), last: at(28, "09:00"), state: "paused" }),
  ]);
  const today = await screen.findByRole("region", { name: "Today" });
  const [first, second] = within(today).getAllByRole("link");
  expect(first).toHaveAccessibleName("09:00 What is on today Helmi");
  expect(first).toHaveAttribute("href", `/heinzel/${helmi}?open=job-day`);
  expect(second).toHaveAccessibleName("18:00 Waters the garden Karl");
  expect(second).toHaveAttribute("href", `/heinzel/${karl}?open=own-1`);
  expect(screen.getByRole("region", { name: "Tomorrow" })).toHaveTextContent("Helmi · 144 times, until 23:50");
  expect(screen.getByRole("region", { name: "Monday 28 December" })).toHaveTextContent("Paused, so it does not come");
  await expectAccessible(container);
});

it("lets go of what was forgotten in a chat beside it, as soon as hz says so", async () => {
  let rows = [row({}), row({ kind: "own", id: "own-1", title: "Reminds you to read the meters" })];
  const heinzel = { session_id: helmi, name: "Helmi", state: "awake", activity: "idle", appearance: null };
  mockApi({
    ...shell,
    "/api/heinzel/sessions": () => ({ sessions: [{ ...heinzel, last_seq: 4 }] }),
    "/api/heinzel/coming": () => ({ zone: "Europe/Berlin", until: at(31, "23:59"), service: true, rows }),
  });
  const { client } = renderAt("/heinzel/week");
  expect(await screen.findByText("Reminds you to read the meters")).toBeVisible();
  await waitFor(() => expect(client.getQueryData(keys.heinzel.sessions)).toBeDefined());
  rows = rows.slice(0, 1);
  const now = { number: 9, parts: ["own", "changes"], now: { ...heinzel, last_seq: 9 }, intelligence: {} };
  const detail = { news: { number: 9, all: false, heinzels: [now], shared: [] }, since: 4 };
  act(() => void window.dispatchEvent(new CustomEvent("hz:heinzels", { detail })));
  await waitFor(() => expect(screen.queryByText("Reminds you to read the meters")).toBeNull());
  expect(screen.getByText("What is on today")).toBeVisible();
});

it("shows what waits for something below the days, with what it waits for and no time", async () => {
  const one = { session_id: karl, name: "Karl", id: "own-rain", title: "Tells you to take in the washing" };
  const watching = [
    { ...one, when: "when it rains", paused: false },
    { ...one, id: "own-2", when: "when it is dark", paused: true },
  ];
  show([], { watching });
  const beside = await screen.findByRole("region", { name: "At no fixed time" });
  const [rain, dark] = within(beside).getAllByRole("link");
  expect(rain).toHaveAccessibleName("Tells you to take in the washing Karl · when it rains");
  expect(rain).toHaveAttribute("href", `/heinzel/${karl}?open=own-rain`);
  expect(dark).toHaveTextContent("Paused, so it does not come");
  expect(screen.queryByText(/do nothing by themselves/)).toBeNull();
});

it("shows those of another workspace with what is known of them", async () => {
  show([row({})]);
  const others = await screen.findByRole("region", { name: "Also" });
  expect(await within(others).findByRole("link", { name: /^Lotte/ })).toHaveTextContent("Noon job, daily at 12:00");
});

it("says that nothing comes, and names what every Heinzel does at night only once", async () => {
  show([row({ standing: true, title: "Thinks back" })]);
  expect(await screen.findByText(/^Your Heinzels do nothing by themselves in the next 7 days/)).toBeVisible();
  expect(screen.queryByText("Thinks back")).toBeNull();
  expect(screen.getByText("At night each Heinzel also thinks back on its day.")).toBeVisible();
});

it("says so when nothing can start", async () => {
  show([row({})], { service: false });
  expect(await screen.findByText("Nothing starts now: hz's background service is off.")).toBeVisible();
});
