// What waits on Today: only the Heinzels that wait are read, and an answered card keeps its line.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { renderPage } from "@/test/heinzelPage";
import { ask, heinzelJobs, pip, view } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { useWaitingAsks, WaitingAsks } from "./WaitingAsks";

const session = (id: string, name: string, waiting: number, state = "awake") => ({
  session_id: id,
  name,
  state,
  waiting_count: waiting,
  appearance: null,
});

function Today() {
  const { shown, open } = useWaitingAsks();
  return (
    <>
      <WaitingAsks shown={shown} />
      <output>{open}</output>
    </>
  );
}

it("shows the cards of those that wait and leaves the others alone", async () => {
  let now = heinzelJobs({ asks: [ask()] });
  const { calls } = mockApi({
    "/api/heinzel/sessions": () => ({
      sessions: [
        session(pip, "Pip", now.asks.length),
        session("hz-quiet", "Mo", 0),
        session("hz-gone", "Ada", 1, "retired"),
      ],
    }),
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": () => {
      now = heinzelJobs({ jobs: [view()] });
      return now;
    },
  });
  renderPage(<Today />);
  expect(await screen.findByRole("region", { name: "Pip wants a job: Look after the blog" })).toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("1");
  const read = calls.filter((call) => new URL(call.url).pathname === "/api/heinzel/jobs");
  expect(new Set(read.map((call) => new URL(call.url).searchParams.get("session_id")))).toEqual(new Set([pip]));
  await userEvent.click(screen.getByRole("button", { name: "Yes, do this" }));
  expect(await screen.findByText(/^Look after the blog is on\./)).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole("button", { name: "Yes, do this" })).not.toBeInTheDocument());
});

it("says nothing when nobody waits", async () => {
  mockApi({ "/api/heinzel/sessions": { sessions: [session("hz-quiet", "Mo", 0)] } });
  const { container } = renderPage(<Today />);
  await waitFor(() => expect(container.querySelector("output")).toHaveTextContent("0"));
  expect(screen.queryByRole("heading")).not.toBeInTheDocument();
});
