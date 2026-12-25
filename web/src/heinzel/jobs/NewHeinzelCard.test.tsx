import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { posted, renderPage } from "@/test/heinzelPage";
import { ask, heinzelJobs, helga, job, kuno, pip, run, view } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { createdWords } from "./access";
import { JobAsks } from "./JobAsks";
import { NewHeinzelCard } from "./NewHeinzelCard";
import type { HeinzelJobs } from "./types";

const born = "hz-01ARZ3NDEKTSV4RRFFQ69G5FBB";
const facts = () => screen.getAllByRole("listitem").map((item) => item.textContent);
const show = (heinzel: typeof kuno) =>
  renderPage(<NewHeinzelCard heinzel={heinzel} home="/Users/ada" busy={false} onAnswer={() => {}} />);

it("says all of a Heinzel that needs nothing: name, purpose, time, notice, no access", () => {
  show(kuno);
  expect(screen.getByRole("region", { name: "Kuno" })).toHaveTextContent("Tells you the time, once an hour.");
  expect(facts()).toEqual([
    "Every hour, on the hour",
    "A notification each time",
    "Needs no access to anything of yours",
  ]);
  expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Create Kuno", "Not now"]);
  expect(screen.queryByText(/still wait for you/)).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("names the job with its time, each thing it may use once, and what always waits", () => {
  const [brief] = helga.jobs;
  const evening = job({ ...brief, job_id: "job-evening", title: "Evening brief", tell: "needs-you" });
  evening.when = { times: ["18:00"], days: ["mon", "tue", "wed", "thu", "fri"], every_minutes: null };
  show({ ...helga, jobs: [...helga.jobs, evening] });
  expect(facts()).toEqual([
    "Morning brief, every day at 07:00",
    "Evening brief, weekdays at 18:00",
    "Its report stands on Today",
    "A notification only when something needs you",
    "Reads your mail",
    "Reads your calendars",
  ]);
  expect(screen.getByText("Any spending, deleting for good and every email still wait for you.")).toBeVisible();
});

it("keeps what it will be told closed, and one press away", async () => {
  const [first] = kuno.jobs;
  show({ ...kuno, jobs: [job({ ...first, task: "Send me the time.\nOnly\u200b that." })] });
  const told = screen.getByText(/^Send me the time\./);
  expect(told.textContent).toBe("Send me the time.\nOnly\\u{200b} that.");
  expect(told).not.toBeVisible();
  await userEvent.click(screen.getByText("What it will be told"));
  expect(told).toBeVisible();
});

it("says plainly what a folder means, with your home folder short", () => {
  show({ ...kuno, jobs: [job({ may: [{ kind: "commands", folder: "/Users/ada/blog", commands: [] }] })] });
  expect(facts()).toContain("Works in ~/blog and may run any command there, with your rights");
});

function hz(after: HeinzelJobs) {
  let answered = false;
  return mockApi({
    "/api/heinzel/jobs": (request: Request) =>
      new URL(request.url).searchParams.get("session_id") === born
        ? after
        : heinzelJobs({ asks: answered ? [] : [ask({ job: null, heinzel: kuno })] }),
    "/api/heinzel/answer-ask": async (request: Request) => {
      answered = true;
      const { yes } = await request.clone().json();
      return { ...heinzelJobs(), created: yes ? born : null };
    },
  });
}

const [time] = kuno.jobs;
const soon = () => new Date(Date.now() + 60_000).toISOString();
const born_jobs = (last: HeinzelJobs["jobs"][number]["last_run"]) =>
  heinzelJobs({ session_id: born, jobs: [view({ job: time, next_run: soon(), last_run: last })] });

it("creates it with one press, then says what comes and where its page is", async () => {
  const { calls } = hz(born_jobs(run({ outcome: "running", seconds: null })));
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  await userEvent.click(await screen.findByRole("button", { name: "Create Kuno" }));
  expect(
    await screen.findByText(
      /^Created\. The first notification is on its way, the next one comes (tomorrow )?at \d\d:\d\d\.$/,
    ),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: "Create Kuno" })).toBeNull();
  expect(screen.getByRole("link", { name: "Open Kuno" })).toHaveAttribute("href", `/heinzel/${born}`);
  const [press] = posted(calls, "/heinzel/answer-ask");
  expect(await press?.json()).toEqual({
    session_id: pip,
    ask_id: "ask-blog-0001",
    digest: "a".repeat(64),
    yes: true,
  });
});

it("creates nobody on Not now", async () => {
  hz(born_jobs(null));
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  await userEvent.click(await screen.findByRole("button", { name: "Not now" }));
  expect(await screen.findByText("All right. Nothing was created.")).toBeVisible();
  await waitFor(() => expect(screen.queryByRole("region", { name: "Kuno" })).toBeNull());
  expect(screen.queryByRole("link")).toBeNull();
});

it.each([
  [{}, "Created. The first notification is on its way, the next one comes at 13:00."],
  [
    { last_run: run({ outcome: "done" }) },
    "Created. The first notification has been sent, the next one comes at 13:00.",
  ],
  [
    { last_run: run({ outcome: "failed", reason: "The model did not answer." }) },
    "Created, but the first time did not work. The model did not answer. The next one comes at 13:00.",
  ],
  [
    { job: helga.jobs[0], next_run: "2026-03-05T06:00:00Z" },
    "Created. It is writing its first report, the next one comes tomorrow at 07:00.",
  ],
])("says after the press only what hz knows: %#", (more, words) => {
  const jobs = [view({ job: time, next_run: "2026-03-04T12:00:00Z", last_run: null, ...more })];
  const now = new Date("2026-03-04T11:20:00Z");
  expect(createdWords(heinzelJobs({ jobs }), now)).toBe(words);
  expect(createdWords(heinzelJobs({ jobs, service: false }), now)).toMatch(
    /\. Nothing starts by itself yet, because the background service is off\.$/,
  );
});
