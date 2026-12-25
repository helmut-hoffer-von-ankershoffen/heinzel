// What a Heinzel's jobs may use in a day: the choice, the pause at the limit, and the one press that goes on.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { posted, renderPage } from "@/test/heinzelPage";
import { heinzelJobs, pip, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { HeldUntilTomorrow, LimitChoice } from "./DayLimit";
import type { HeinzelJobs } from "./types";

const held = { usd: 1, used_usd: 1.024, until: "2026-03-05T00:00:00+01:00", went_on: 0 };
const free = { usd: 1, used_usd: 0.12, until: null, went_on: 0 };
const jobs = (limit: HeinzelJobs["limit"]) => heinzelJobs({ jobs: [view()], limit });

const sent = (calls: Request[], path: string) =>
  Promise.all(posted(calls, path).map((request) => request.clone().json()));

it("says that the jobs wait for tomorrow, and one press lets them go on", async () => {
  const { calls } = mockApi({ "/api/heinzel/go-on": jobs(free) });
  const { container } = renderPage(<HeldUntilTomorrow sessionId={pip} jobs={jobs(held)} />);
  expect(
    screen.getByText("Paused until tomorrow: its jobs used about $1.02 today, and their limit is $1.00 a day."),
  ).toBeVisible();
  await expectAccessible(container);
  await userEvent.click(screen.getByRole("button", { name: "Go on today" }));
  await waitFor(async () => expect(await sent(calls, "/api/heinzel/go-on")).toEqual([{ session_id: pip }]));
});

it("says nothing while there is room", () => {
  mockApi({});
  renderPage(<HeldUntilTomorrow sessionId={pip} jobs={jobs(free)} />);
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("sets another amount, or none, at once", async () => {
  const { calls } = mockApi({ "/api/heinzel/limit-jobs": jobs(free) });
  const { container } = renderPage(<LimitChoice sessionId={pip} jobs={jobs(free)} />);
  const choice = screen.getByRole("combobox", { name: "What its jobs may use in a day" });
  expect(choice).toHaveDisplayValue("Up to $1.00");
  await expectAccessible(container);
  await userEvent.selectOptions(choice, "Up to $2.00");
  await userEvent.selectOptions(choice, "No limit");
  await waitFor(async () =>
    expect(await sent(calls, "/api/heinzel/limit-jobs")).toEqual([
      { session_id: pip, usd: 2 },
      { session_id: pip, usd: null },
    ]),
  );
});

it("keeps an amount that is none of the choices", () => {
  mockApi({});
  renderPage(<LimitChoice sessionId={pip} jobs={jobs({ ...free, usd: 0.75 })} />);
  expect(screen.getByRole("combobox")).toHaveDisplayValue("Up to $0.75");
});

it("says why when hz did not take it", async () => {
  mockApi({
    "/api/heinzel/limit-jobs": { status: 400, body: { error: "The disk is full" } },
  });
  renderPage(<LimitChoice sessionId={pip} jobs={jobs(free)} />);
  await userEvent.selectOptions(screen.getByRole("combobox"), "No limit");
  expect(await screen.findByRole("alert")).toHaveTextContent("The limit did not change: The disk is full");
});
