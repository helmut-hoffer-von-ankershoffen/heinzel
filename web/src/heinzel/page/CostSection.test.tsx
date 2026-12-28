// What a Heinzel costs, on its page: only its own rows, in words, and a sentence where it used nothing.
import { screen } from "@testing-library/react";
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
    const { container } = renderPage(<CostSection sessionId={sessionId} name="Helmi" />);
    expect(
      await screen.findByText(
        "Used this month, at the AI's list prices. Your subscription covers it, so you pay none of this:",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("The time").nextSibling).toHaveTextContent("about 80 cents for 240 runs");
    expect(screen.getByText("Talking with you").nextSibling).toHaveTextContent("about 45 cents for 3 answers");
    expect(screen.queryByText("Not mine")).not.toBeInTheDocument();
    await expectAccessible(container);
  });

  it("says that a price is not known, never that it was little", async () => {
    const onKey = (key: string, cost: number, unpriced: number) => ({ ...row(key, "Helmi", 12, cost), unpriced });
    const job = [onKey(`${sessionId}/job-a`, 0, 12), onKey(`${sessionId}/job-b`, 0.4, 3)];
    mockApi({ "/api/ai/usage": { breakdowns: { heinzel: [{ ...onKey(sessionId, 0.4, 16), runs: 30 }], job } } });
    renderPage(<CostSection sessionId={sessionId} name="Helmi" />);
    const [first, second] = await screen.findAllByText("Helmi");
    expect(first?.nextSibling).toHaveTextContent("Price not known");
    expect(second?.nextSibling).toHaveTextContent("about 40 cents for 12 runs, and more at a price hz doesn't know");
    expect(screen.getByText("Talking with you").nextSibling).toHaveTextContent("Price not known");
  });

  it("says what would cost something to a person whose Heinzel used nothing yet", async () => {
    mockApi({ "/api/ai/usage": { breakdowns: { heinzel: [row("hz-other", "Tom", 9, 9)], job: [] } } });
    renderPage(<CostSection sessionId={sessionId} name="Helmi" />);
    expect(await screen.findByText("Only Helmi's answers and work cost something.")).toBeInTheDocument();
    expect(screen.queryByText(/subscription/)).not.toBeInTheDocument();
  });

  it("offers the limit of a day to a Heinzel with a job, also before its first run", async () => {
    mockApi({ "/api/ai/usage": { breakdowns: {} }, "/api/heinzel/jobs": heinzelJobs({ jobs: [view()] }) });
    renderPage(<CostSection sessionId={sessionId} name="Helmi" />);
    expect(await screen.findByRole("combobox", { name: "What its jobs may use in a day" })).toBeVisible();
  });
});
