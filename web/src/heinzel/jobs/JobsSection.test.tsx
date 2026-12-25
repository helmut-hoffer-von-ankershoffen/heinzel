// The jobs on the Heinzel's page: the role, the rows with their runs, what a person can do with them, and the form.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";
import { posted, renderPage } from "@/test/heinzelPage";
import { ask, heinzelJobs, job, pip, run, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { JobsSection } from "./JobsSection";
import type { HeinzelJobs } from "./types";

beforeEach(() => sessionStorage.clear());

const answers = [
  {
    says: "Whether the page answers",
    command: "curl https://blog.example/",
    outcome: "answered",
    exit_code: 0,
    seconds: 1,
    output: "<b>200</b>",
    cut: false,
    note: "",
  },
  {
    says: "Dead links",
    command: "sh bin/check-links",
    outcome: "failed",
    exit_code: 2,
    seconds: 1,
    output: "",
    cut: false,
    note: "It ended with an error. Not known.",
  },
];

function show(start: HeinzelJobs, more: Record<string, unknown> = {}, retired = false) {
  let now = start;
  const set = (next: HeinzelJobs) => {
    now = next;
    return next;
  };
  const api = mockApi({
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/job-runs": [run()],
    "/api/heinzel/job-run": run({ answers: answers as never }),
    ...more,
  });
  return { set, ...api, ...renderPage(<JobsSection sessionId={pip} name="Pip" look={{}} retired={retired} />) };
}

const openRow = async () => {
  await userEvent.click(await screen.findByRole("heading", { name: /^Look after the blog/, level: 3 }));
  return screen.getByRole("button", { name: "Remove" });
};

it("shows each job with its times, how it stands and the last report's first line", async () => {
  const { container } = show(
    heinzelJobs({
      jobs: [
        view(),
        view({
          job: job({ job_id: "job-2", title: "Watch the backup" }),
          state: "paused",
          next_run: null,
          last_run: run({ outcome: "failed", reason: "The folder is not there any more." }),
        }),
        view({ job: job({ job_id: "job-3", title: "Not yet" }), state: "waiting" }),
      ],
    }),
  );
  const [blog, backup, ...rest] = (await screen.findAllByRole("heading", { level: 3 })).map((one) => one.closest("li"));
  expect(rest).toHaveLength(0);
  expect(blog).toHaveTextContent("Every day at 00:25 and 07:25");
  expect(blog).toHaveTextContent(/On/);
  expect(blog).toHaveTextContent(/The blog is well\. The page answers, and all 212 links work\./);
  expect(blog).not.toHaveTextContent("The last text went out");
  expect(backup).toHaveTextContent("Paused");
  expect(backup).toHaveTextContent("It runs again when you say so.");
  expect(backup).toHaveTextContent("The folder is not there any more.");
  await expectAccessible(container);
});

it("opens a run with its report and what it saw, as plain text and in words", async () => {
  const { container } = show(heinzelJobs({ jobs: [view()] }));
  await openRow();
  const runs = await screen.findByText(/^The blog is well\. The page answers/);
  await userEvent.click(runs);
  expect(await screen.findByText("The last text went out yesterday evening.")).toBeInTheDocument();
  await userEvent.click(await screen.findByText("What it saw (2)"));
  expect(screen.getByText("answered")).toBeInTheDocument();
  expect(screen.getByText("ended with error 2")).toBeInTheDocument();
  expect(screen.getByText("It ended with an error. Not known.")).toBeInTheDocument();
  const output = screen.getByRole("region", { name: "What it printed: Whether the page answers" });
  expect(output).toHaveTextContent("<b>200</b>");
  expect(output.querySelector("b")).toBeNull();
  await expectAccessible(container);
});

it("pauses, resumes and tries a job, and says why when hz refuses", async () => {
  const { calls, set } = show(heinzelJobs({ jobs: [view()] }), {
    "/api/heinzel/pause-job": () => set(heinzelJobs({ jobs: [view({ state: "paused", next_run: null })] })),
    "/api/heinzel/resume-job": () => set(heinzelJobs({ jobs: [view()] })),
    "/api/heinzel/run-job-now": { status: 400, body: { error: "The folder is not there any more" } },
  });
  await openRow();
  await userEvent.click(screen.getByRole("button", { name: "Pause" }));
  const resume = await screen.findByRole("button", { name: "Resume" });
  expect(screen.queryByRole("button", { name: "Try it now" })).not.toBeInTheDocument();
  await userEvent.click(resume);
  await userEvent.click(await screen.findByRole("button", { name: "Try it now" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("It did not start. The folder is not there any more.");
  expect(await posted(calls, "/heinzel/pause-job")[0]?.json()).toEqual({ session_id: pip, job_id: "job-blog-0001" });
});

it("removes a job only after asking once", async () => {
  const { calls, set } = show(heinzelJobs({ jobs: [view()] }), {
    "/api/heinzel/remove-job": () => set(heinzelJobs()),
  });
  await userEvent.click(await openRow());
  const dialog = within(await screen.findByRole("alertdialog", { name: "Remove Look after the blog?" }));
  expect(dialog.getByRole("button", { name: "Keep it" })).toHaveFocus();
  await userEvent.click(dialog.getByRole("button", { name: "Keep it" }));
  expect(posted(calls, "/heinzel/remove-job")).toHaveLength(0);
  await userEvent.click(screen.getByRole("button", { name: "Remove" }));
  await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove" }));
  expect(await screen.findByText("No job yet. Pip does something only when you write to it.")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Jobs" })).toHaveFocus();
});

it("changes what it is there for, and keeps the words when hz did not save them", async () => {
  let works = false;
  const { calls, set } = show(heinzelJobs({ role: "" }), {
    "/api/heinzel/set-role": () =>
      works ? set(heinzelJobs({ role: "Look after my blog." })) : { status: 503, body: { error: "hz is away" } },
  });
  expect(await screen.findByText("Nobody has said it yet.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Say what Pip is there for" }));
  const field = screen.getByRole("textbox", { name: "What is Pip there for?" });
  expect(field).toHaveFocus();
  await userEvent.type(field, "Look after my blog.");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("hz is away.");
  expect(field).toHaveValue("Look after my blog.");
  works = true;
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Look after my blog.")).toBeInTheDocument();
  expect(posted(calls, "/heinzel/set-role")).toHaveLength(2);
});

it("says once that nothing starts by itself without the background service", async () => {
  show(heinzelJobs({ service: false, jobs: [view()] }), {
    "/api/system/daemon/status": { installed: false, supported: true, paused: false },
  });
  expect(
    await screen.findByText("No job starts by itself, because the background service is off."),
  ).toBeInTheDocument();
  expect(screen.queryByText(/^Runs next/)).not.toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole("button", { name: "Turn it on" })).toBeEnabled());
});

it("lets a retired Heinzel's jobs be read and gives it no new one", async () => {
  show(heinzelJobs({ jobs: [view({ next_run: null, problem: "This Heinzel is retired." })] }), {}, true);
  expect(await screen.findByText("This Heinzel is retired.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Give it a job" })).not.toBeInTheDocument();
});

it("changes a job in the same form and ends with the same card", async () => {
  const { calls, set } = show(heinzelJobs({ jobs: [view()] }), {
    "/api/heinzel/ask-job": async (request: Request) => {
      const { job: wanted } = await request.clone().json();
      const asked = ask({ by: "person", why: "", job: wanted, approved: job(), digest: "d".repeat(64) });
      set(heinzelJobs({ jobs: [view({ open_ask: asked })], asks: [asked] }));
      return asked;
    },
    "/api/heinzel/answer-ask": () => set(heinzelJobs({ jobs: [view()] })),
  });
  await openRow();
  await userEvent.click(screen.getByRole("button", { name: "Change" }));
  const form = within(await screen.findByRole("dialog", { name: "What should Pip do?" }));
  const name = form.getByRole("textbox", { name: "A short name for the job" });
  expect(name).toHaveValue("Look after the blog");
  await userEvent.type(name, "s");
  await userEvent.click(form.getByRole("button", { name: "Next" }));
  expect(form.getByText("So it runs: every day at 00:25 and 07:25.")).toBeInTheDocument();
  await userEvent.click(form.getByRole("button", { name: "Next" }));
  // What is folded away says that something is there.
  expect(form.getByText("More, with your own: exit codes, parts it hears")).toBeInTheDocument();
  await userEvent.click(form.getByRole("button", { name: "Next" }));
  const card = within(await form.findByRole("region", { name: "Your change to Look after the blogs" }));
  expect(card.getByText("Before: Look after the blog")).toBeInTheDocument();
  expect(await posted(calls, "/heinzel/ask-job")[0]?.json()).toMatchObject({
    job: job({ title: "Look after the blogs" }),
  });
  await userEvent.click(card.getByRole("button", { name: "Yes, do this" }));
  expect(await form.findByText(/^Look after the blog is on\./)).toBeInTheDocument();
  await userEvent.click(form.getByRole("button", { name: "Done" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("brings the keyboard to what was added, and back to the button after a removal", async () => {
  show(heinzelJobs());
  await userEvent.click(await screen.findByRole("button", { name: "Give it a job" }));
  const form = within(await screen.findByRole("dialog"));
  await userEvent.click(form.getByRole("button", { name: "Prepare my day" }));
  await userEvent.click(form.getByRole("button", { name: "Next" }));
  await userEvent.click(form.getByRole("button", { name: "Another time" }));
  expect(form.getByLabelText("Time 2")).toHaveFocus();
  await userEvent.click(form.getByRole("button", { name: "Remove Time 2" }));
  expect(form.getByRole("button", { name: "Another time" })).toHaveFocus();
  await userEvent.click(form.getByRole("button", { name: "Next" }));
  await userEvent.click(form.getByRole("button", { name: "Let it run a command" }));
  expect(form.getByLabelText("The folder it runs in")).toHaveFocus();
  await userEvent.click(form.getByRole("button", { name: "Another command" }));
  expect(form.getAllByLabelText("What does it tell you?")[1]).toHaveFocus();
  await userEvent.click(form.getByRole("button", { name: "Remove this command: 2" }));
  expect(form.getByRole("button", { name: "Another command" })).toHaveFocus();
  await userEvent.click(form.getByRole("button", { name: "Remove this command: 1" }));
  expect(form.getByRole("button", { name: "Let it run a command" })).toHaveFocus();
});

it("asks once before it throws written words away, and says why hz takes a job not", async () => {
  show(heinzelJobs(), { "/api/heinzel/ask-job": { status: 400, body: { error: "A Heinzel can have 20 jobs" } } });
  await userEvent.click(await screen.findByRole("button", { name: "Give it a job" }));
  const form = within(await screen.findByRole("dialog"));
  await userEvent.click(form.getByRole("button", { name: "Get my one-to-ones ready" }));
  await userEvent.click(form.getByRole("button", { name: "Close" }));
  const leaving = within(await screen.findByRole("alertdialog", { name: "Leave without this job?" }));
  await userEvent.click(leaving.getByRole("button", { name: "Keep writing" }));
  for (let step = 0; step < 3; step += 1) await userEvent.click(form.getByRole("button", { name: "Next" }));
  expect(await form.findByRole("alert")).toHaveTextContent("A Heinzel can have 20 jobs.");
  await userEvent.click(form.getByRole("button", { name: "Close" }));
  await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Throw it away" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  await userEvent.click(screen.getByRole("button", { name: "Give it a job" }));
  expect(await screen.findByRole("textbox", { name: "A short name for the job" })).toHaveValue("");
});

it("offers the data a job can read here, and keeps in sight what a job names besides", async () => {
  const reads = job({ may: [{ kind: "read", data: "mail" }] });
  show(heinzelJobs({ jobs: [view({ job: reads })], readable: ["calendar"] }));
  await userEvent.click(await screen.findByRole("heading", { name: /^Look after the blog/ }));
  await userEvent.click(screen.getByRole("button", { name: "Change" }));
  const form = screen.getByRole("dialog");
  await userEvent.click(within(form).getByRole("button", { name: "Next" }));
  await userEvent.click(within(form).getByRole("button", { name: "Next" }));
  const kinds = () =>
    within(form)
      .getAllByRole("checkbox")
      .map((box) => (box as HTMLInputElement).labels?.[0]?.textContent);
  expect(kinds()).toEqual(["Calendar", "Mail"]);
  await userEvent.click(within(form).getByRole("checkbox", { name: "Mail" }));
  expect(kinds()).toEqual(["Calendar"]);
});
