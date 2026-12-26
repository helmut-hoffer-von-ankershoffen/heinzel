// "What it costs" on the Heinzel's page: only its own rows, in words, and nothing where nothing is known.
import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderPage, sessionId } from "@/test/heinzelPage";
import { heinzelJobs, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { CostSection } from "./CostSection";

const row = (key: string, name: string, runs: number, cost_usd: number) => ({
  key,
  name,
  of: null,
  runs,
  tokens: 1,
  input_tokens: 1,
  output_tokens: 0,
  cost_usd,
  covered_usd: cost_usd,
  unpriced: 0,
});

describe("what a Heinzel costs", () => {
  it("says the month, each job and the talk", async () => {
    mockApi({
      "/api/ai/usage": {
        breakdowns: {
          heinzel: [row("hz-other", "Tom", 9, 9), row(sessionId, "Helmi", 243, 1.25)],
          job: [row("hz-other/job-time", "Not mine", 9, 9), row(`${sessionId}/job-time`, "The time", 240, 0.8)],
        },
      },
    });
    const { container } = renderPage(<CostSection sessionId={sessionId} />);
    await screen.findByRole("heading", { name: "What it costs" });
    expect(screen.getByText("This month").nextSibling).toHaveTextContent("Worth about $1.25 · your plan covers it");
    expect(screen.getByText("The time").nextSibling).toHaveTextContent("about $0.80 for 240 runs");
    expect(screen.getByText("Talking with you").nextSibling).toHaveTextContent("about $0.45 for 3 answers");
    expect(screen.queryByText("Not mine")).not.toBeInTheDocument();
    await expectAccessible(container);
  });

  it("says that a price is not known, never that it was little", async () => {
    const onKey = (key: string, cost: number, unpriced: number) => ({ ...row(key, "Helmi", 12, cost), unpriced });
    const job = [onKey(`${sessionId}/job-a`, 0, 12), onKey(`${sessionId}/job-b`, 0.4, 3)];
    mockApi({ "/api/ai/usage": { breakdowns: { heinzel: [{ ...onKey(sessionId, 0.4, 16), runs: 30 }], job } } });
    renderPage(<CostSection sessionId={sessionId} />);
    expect((await screen.findByText("This month")).nextSibling).toHaveTextContent(
      "Worth about $0.40 · your plan covers it, and more at a price hz doesn't know",
    );
    const [first, second] = screen.getAllByText("Helmi");
    expect(first?.nextSibling).toHaveTextContent("Price not known");
    expect(second?.nextSibling).toHaveTextContent("about $0.40 for 12 runs, and more at a price hz doesn't know");
    expect(screen.getByText("Talking with you").nextSibling).toHaveTextContent("Price not known");
  });

  it("is not there for a Heinzel that used nothing yet", async () => {
    mockApi({ "/api/ai/usage": { breakdowns: { heinzel: [row("hz-other", "Tom", 9, 9)], job: [] } } });
    const { client } = renderPage(<CostSection sessionId={sessionId} />);
    await waitFor(() => expect(client.getQueryData(["ai", "usage", "month"])).toBeDefined());
    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
  });

  it("offers the limit of a day to a Heinzel with a job, also before its first run, and to no retired one", async () => {
    const answers = { "/api/ai/usage": { breakdowns: {} }, "/api/heinzel/jobs": heinzelJobs({ jobs: [view()] }) };
    mockApi(answers);
    const { unmount } = renderPage(<CostSection sessionId={sessionId} />);
    expect(await screen.findByRole("combobox", { name: "What its jobs may use in a day" })).toBeVisible();
    unmount();
    const { client } = renderPage(<CostSection sessionId={sessionId} retired />);
    await waitFor(() => expect(client.getQueryData(["ai", "usage", "month"])).toBeDefined());
    expect(screen.queryByRole("heading")).not.toBeInTheDocument();
  });
});
