// Today reads the reports again when a Heinzel begins and ends its work, and not for every entry in between.
import { useQuery } from "@tanstack/react-query";
import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { renderPage } from "@/test/heinzelPage";
import { pip } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { useReportsFollowRuns } from "./todayReports";

afterEach(() => vi.useRealTimers());

let reads = 0;
function Card() {
  useReportsFollowRuns();
  const { data } = useQuery({
    queryKey: ["ui", "widgets", "heinzel:job-reports"],
    queryFn: async () => ++reads,
    staleTime: Number.POSITIVE_INFINITY,
  });
  return <output>{data}</output>;
}

const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

it("shows a report within seconds after its run", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  reads = 0;
  let one = { activity: "idle", last_seq: 4 };
  mockApi({
    "/api/heinzel/sessions": () => ({ sessions: [{ session_id: pip, name: "Pip", state: "awake", ...one }] }),
  });
  renderPage(<Card />);
  await waitFor(() => expect(screen.getByRole("status")).not.toBeEmptyDOMElement());
  await pass(1_000);
  const before = reads;

  one = { activity: "working", last_seq: 7 };
  await pass(20_000);
  await waitFor(() => expect(reads).toBe(before + 1));

  one = { activity: "working", last_seq: 12 };
  await pass(4_000);
  expect(reads).toBe(before + 1);

  one = { activity: "idle", last_seq: 15 };
  await pass(2_500);
  await waitFor(() => expect(reads).toBe(before + 2));

  await pass(60_000);
  expect(reads).toBe(before + 2);
});
