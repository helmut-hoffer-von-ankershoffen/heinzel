import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { JobAsks } from "@/heinzel/jobs/JobAsks";
import type { HeinzelAsk } from "@/heinzel/jobs/types";
import { posted, renderPage } from "@/test/heinzelPage";
import { ask, cardDone, heinzelJobs, pip } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";

const hears: NonNullable<HeinzelAsk["hears"]> = {
  agent: "Claude on larch",
  company: "Anthropic",
  kinds: ["mail", "calendar"],
  task: "When does the choir meet?",
  answer: "On Friday, Ida writes.",
  token: false,
  more: 0,
};

function hz(more: Partial<typeof hears> = {}) {
  let now = heinzelJobs({ asks: [ask({ access: null, why: "", hears: { ...hears, ...more } })] });
  const { calls } = mockApi({
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": () => {
      now = heinzelJobs({ done: [cardDone({ about: "hears", says: "it may hear this" })] });
      return now;
    },
  });
  return renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />) && calls;
}

it("says who would hear what, with the words that go out, and one press lets it", async () => {
  const calls = hz();
  expect(
    await screen.findByRole("heading", {
      name: "May Claude on larch hear what Pip read in your mail and your calendars?",
    }),
  ).toBeVisible();
  expect(
    screen.getByText(
      "It says it belongs to Anthropic, so what it hears goes there. Any program on this computer can use this name.",
    ),
  ).toBeVisible();
  expect(screen.getByRole("region", { name: "It asked for" })).toHaveTextContent("When does the choir meet?");
  expect(screen.getByRole("region", { name: "The answer that waits" })).toHaveTextContent("On Friday, Ida writes.");
  await expectAccessible(document.body);
  await userEvent.click(screen.getByRole("button", { name: "Yes, it may" }));
  expect(await screen.findByText("Saved: it may hear this.")).toBeVisible();
  const [press] = posted(calls, "/heinzel/answer-ask");
  expect(await press?.json()).toMatchObject({ digest: "a".repeat(64), yes: true });
});

it("says so when nobody knows whose AI it is", async () => {
  hz({ company: null });
  expect(await screen.findByText(/^hz doesn't know which AI company is behind it\./)).toBeVisible();
});

it("says how many more answers go out with a yes, and nothing of a claim when a token proves the name", async () => {
  hz({ token: true, more: 2 });
  expect(await screen.findByText("2 more answers for it wait and go out as well.")).toBeVisible();
  expect(screen.queryByText(/Any program on this computer/)).toBeNull();
});
