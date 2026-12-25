import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { posted, renderPage } from "@/test/heinzelPage";
import { ask, heinzelJobs, pip, run, view } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { JobAsks } from "./JobAsks";
import type { HeinzelJobs } from "./types";

const show = (more: Partial<Parameters<typeof JobAsks>[0]> = {}) =>
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} {...more} />);

function hz(start: HeinzelJobs, press: (body: { digest: string; yes: boolean }) => unknown) {
  let now = start;
  const api = mockApi({
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": async (request: Request) => press(await request.clone().json()),
    "/api/heinzel/run-job-now": () => run({ outcome: "running", seconds: null }),
  });
  return {
    ...api,
    set: (next: HeinzelJobs) => {
      now = next;
      return next;
    },
  };
}

it("turns into one line after a yes, with the next run and Try it now", async () => {
  const on = heinzelJobs({ jobs: [view({ last_run: null, next_run: new Date(Date.now() + 60_000).toISOString() })] });
  const { calls, set } = hz(heinzelJobs({ asks: [ask()] }), () => set(on));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Yes, do this" }));
  expect(
    await screen.findByText(/^Look after the blog is on\. It runs next (today|tomorrow) at \d\d:\d\d\.$/),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: "Yes, do this" })).toBeNull();
  const [press] = posted(calls, "/heinzel/answer-ask");
  expect(await press?.json()).toEqual({
    session_id: pip,
    ask_id: "ask-blog-0001",
    digest: "a".repeat(64),
    yes: true,
  });
  expect(screen.getByRole("region", { name: "Pip asks you" })).toHaveFocus();
  await userEvent.click(screen.getByRole("button", { name: "Try it now" }));
  await waitFor(() => expect(posted(calls, "/heinzel/run-job-now")).toHaveLength(1));
});

it("is gone after a no", async () => {
  const { set } = hz(heinzelJobs({ asks: [ask()] }), () => set(heinzelJobs()));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "No" }));
  expect(await screen.findByText("All right. Nothing changed.")).toBeVisible();
  expect(screen.queryByRole("heading", { level: 3 })).toBeNull();
});

it("shows the new text when hz refuses the old one, and never sends the old one again", async () => {
  const newer = ask({ ask_id: "ask-blog-0002", digest: "b".repeat(64), why: "Now with the links, too." });
  const { calls, set } = hz(heinzelJobs({ asks: [ask()] }), ({ digest }) => {
    if (digest === newer.digest) return heinzelJobs({ jobs: [view()] });
    set(heinzelJobs({ asks: [newer] }));
    return { status: 409, body: { error: "This is not the text you saw" } };
  });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Yes, do this" }));
  expect(await screen.findByText(/^This question has changed\./)).toBeVisible();
  expect(screen.getByText("Now with the links, too.")).toBeVisible();
  const yes = screen.getByRole("button", { name: "Yes, do this" });
  await waitFor(() => expect(yes).toBeEnabled(), { timeout: 3000 });
  await userEvent.click(yes);
  await screen.findByText(/^Look after the blog is on\./);
  const sent = await Promise.all(posted(calls, "/heinzel/answer-ask").map((call) => call.json()));
  expect(sent.map((body) => body.digest)).toEqual(["a".repeat(64), "b".repeat(64)]);
});

it("says so when the question was answered elsewhere, and hz's reason when a press does not count", async () => {
  let gone = false;
  const { set } = hz(heinzelJobs({ asks: [ask()] }), () => {
    if (gone) set(heinzelJobs());
    return { status: 400, body: { error: "Only a press in the app can do this" } };
  });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Yes, do this" }));
  const said = await screen.findByRole("alert");
  expect(said).toHaveTextContent("Only a press in the app can do this.");
  gone = true;
  await waitFor(() => expect(screen.getByRole("button", { name: "Yes, do this" })).toBeEnabled());
  await userEvent.click(screen.getByRole("button", { name: "Yes, do this" }));
  expect(await screen.findByText("That question was already answered or taken back.")).toBeVisible();
});

it("shows nothing without a question, and only one when asked for one", async () => {
  const other = ask({ ask_id: "ask-other", job: null, move: { workspace: "Studio" } });
  hz(heinzelJobs({ asks: [ask(), other] }), () => null);
  show({ only: "ask-other" });
  const list = await screen.findByRole("list");
  expect(
    within(list)
      .getAllByRole("heading", { level: 3 })
      .map((item) => item.textContent),
  ).toEqual(["Pip wants to move to Studio"]);
});

const option = (name: string, title: string) => ({ name, title, status: "ready", in_use: false });

it.each([
  ["a subscription", null, "plan", "Your subscription, through Claude Code."],
  ["a key", null, "api", "Your key, through Claude Code. It is billed by use."],
  ["an access hz knows no more of", null, null, "Claude Code."],
  ["an access of its own", "chatgpt", "plan", "ChatGPT plan."],
])("says who pays: %s", async (_, provider, billing, line) => {
  mockApi({
    "/api/heinzel/jobs": heinzelJobs({ asks: [ask()] }),
    "/api/heinzel/level": { session_id: pip, provider, level: "auto", model: null, runs_as: null, problem: null },
    "/api/ai/access/list": { selected: "claude-code", options: [option("chatgpt", "ChatGPT plan")] },
    "/api/ai/models": { access: "claude-code", title: "Claude Code", billing, models: [], efforts: [] },
  });
  show();
  expect(await screen.findByText(line)).toBeVisible();
});

it("has no such line when hz can't tell", async () => {
  mockApi({
    "/api/heinzel/jobs": heinzelJobs({ asks: [ask()] }),
    "/api/ai/access/list": { selected: null, options: [] },
    "/api/ai/models": { access: null, title: "", billing: null, models: [], efforts: [] },
  });
  show();
  await screen.findByRole("button", { name: "Yes, do this" });
  expect(screen.queryByText("Who pays")).toBeNull();
});
