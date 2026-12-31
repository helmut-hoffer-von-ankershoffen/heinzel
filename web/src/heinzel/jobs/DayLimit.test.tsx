// What a Heinzel's jobs may use in a day: the choice, the pause at the limit, and the one press that goes on.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { posted, renderPage } from "@/test/heinzelPage";
import { heinzelJobs, pip, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { typeDuringCommit } from "@/test/typing";
import { HeldUntilTomorrow, LimitChoice } from "./DayLimit";
import type { HeinzelJobs } from "./types";

const held = {
  usd: 1,
  used_usd: 1.024,
  counted_usd: 1.024,
  until: "2026-03-05T00:00:00+01:00",
  went_on: 0,
  unpriced: false,
};
const free = { usd: 1, used_usd: 0.12, counted_usd: 0.12, until: null, went_on: 0, unpriced: false };
const jobs = (limit: HeinzelJobs["limit"]) => heinzelJobs({ jobs: [view()], limit });

const sent = (calls: Request[], path: string) =>
  Promise.all(posted(calls, path).map((request) => request.clone().json()));

it("says that the jobs wait for tomorrow, and one press lets them go on", async () => {
  const { calls } = mockApi({ "/api/heinzel/go-on": jobs(free) });
  const { container } = renderPage(<HeldUntilTomorrow sessionId={pip} jobs={jobs(held)} />);
  expect(
    screen.getByText(
      "Paused until tomorrow: its jobs used about $1.02 today at list prices, and their limit is $1.00 a day.",
    ),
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
      { session_id: pip, usd: "2" },
      { session_id: pip, usd: "none" },
    ]),
  );
});

it("keeps an amount that is none of the choices", () => {
  mockApi({});
  renderPage(<LimitChoice sessionId={pip} jobs={jobs({ ...free, usd: 0.75 })} />);
  expect(screen.getByRole("combobox")).toHaveDisplayValue("Up to $0.75");
});

it("keeps the acknowledged amount when a custom option goes away during a native pick", async () => {
  const { calls } = mockApi({ "/api/heinzel/limit-jobs": jobs(free) });
  const client = new QueryClient();
  const at = (usd: number) => (
    <QueryClientProvider client={client}>
      <LimitChoice sessionId={pip} jobs={jobs({ ...free, usd })} />
    </QueryClientProvider>
  );
  const { rerender } = render(at(0.75));
  const choice = screen.getByRole("combobox", { name: "What its jobs may use in a day" });
  await userEvent.selectOptions(choice, "1");
  await waitFor(async () =>
    expect(await sent(calls, "/api/heinzel/limit-jobs")).toEqual([{ session_id: pip, usd: "1" }]),
  );

  // The earlier choice is acknowledged and removes the old custom option before React reads the new pick.
  typeDuringCommit(choice, "0.75", () => rerender(at(1)));
  await waitFor(async () =>
    expect(await sent(calls, "/api/heinzel/limit-jobs")).toEqual([
      { session_id: pip, usd: "1" },
      { session_id: pip, usd: "1" },
    ]),
  );
  expect(choice).toHaveValue("1");
});

it("says that it can't hold an AI whose price hz doesn't know", () => {
  mockApi({});
  renderPage(<LimitChoice sessionId={pip} jobs={jobs({ ...free, unpriced: true })} />);
  expect(screen.getByText(/^The price of its AI is not known here, so this limit can't hold its jobs/)).toBeVisible();
  expect(screen.queryByText(/^Then they pause/)).not.toBeInTheDocument();
});

it("says that more than the limit was used because the person let them go on", () => {
  mockApi({});
  renderPage(<LimitChoice sessionId={pip} jobs={jobs({ ...free, used_usd: 1.3, counted_usd: 0.3, went_on: 1 })} />);
  expect(screen.getByText("You let them go on today: about $1.30 used so far.")).toBeVisible();
});

it("says why when hz did not take it", async () => {
  mockApi({
    "/api/heinzel/limit-jobs": { status: 400, body: { error: "The disk is full" } },
  });
  renderPage(<LimitChoice sessionId={pip} jobs={jobs(free)} />);
  await userEvent.selectOptions(screen.getByRole("combobox"), "No limit");
  expect(await screen.findByRole("alert")).toHaveTextContent("The limit did not change: The disk is full");
});
