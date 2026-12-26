// The jobs on the Heinzel's page: the role, each job as a text box and a time that saves itself, its runs, and what a
// person can do with it. Three cases, each on made-up data: a watch over a project, a private life, leading a team.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { posted, renderPage } from "@/test/heinzelPage";
import { heinzelJobs, job, morning, pip, run, talks, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { JobsSection } from "./JobsSection";
import type { HeinzelJob, HeinzelJobs } from "./types";

type Saved = {
  session_id: string;
  at?: string[];
  days?: string[];
  every_minutes?: number;
  first?: string;
  last?: string;
} & Omit<HeinzelJob, "when">;

/** hz as it keeps jobs: a saved one replaces the one with its id, and a new one gets an id. */
function show(start: HeinzelJobs, more: Record<string, unknown> = {}, retired = false) {
  let now = start;
  const set = (next: HeinzelJobs) => {
    now = next;
    return next;
  };
  const saved: Saved[] = [];
  const api = mockApi({
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/job-runs": [run()],
    "/api/heinzel/save-job": async (request: Request) => {
      const body = (await request.clone().json()) as Saved;
      saved.push(body);
      const { session_id: _, at = [], days = [], every_minutes = null, first, last, ...rest } = body;
      const when = { times: at, days, every_minutes, first: first || null, last: last || null } as HeinzelJob["when"];
      const kept = { ...rest, when, job_id: rest.job_id || "job-new", title: rest.title || "Its first words" };
      const jobs = now.jobs.some((one) => one.job.job_id === kept.job_id)
        ? now.jobs.map((one) => (one.job.job_id === kept.job_id ? { ...one, job: kept } : one))
        : [...now.jobs, view({ job: kept, last_run: null })];
      return set({ ...now, jobs });
    },
    ...more,
  });
  const page = renderPage(<JobsSection sessionId={pip} name="Pip" look={{}} retired={retired} />);
  return { set, saved, ...api, ...page };
}
const task = () => screen.findByRole("textbox", { name: "What should Pip do?" });

it("shows each job with its times, how it stands and the last report's first line", async () => {
  const backup = view({
    job: job({ job_id: "job-2", title: "Watch the backup" }),
    state: "paused",
    next_run: null,
    last_run: run({ outcome: "failed", reason: "The folder is not there any more." }),
  });
  const { container } = show(heinzelJobs({ jobs: [view(), backup] }));
  const [first, second, ...rest] = (await screen.findAllByRole("heading", { level: 3 })).map((one) =>
    one.closest("li"),
  );
  expect(rest).toHaveLength(0);
  expect(first).toHaveTextContent("Every day at 00:25 and 07:25");
  expect(first).toHaveTextContent(/The blog is well\. The page answers, and all 212 links work\./);
  expect(first).not.toHaveTextContent("The last text went out");
  expect(second).toHaveTextContent("Paused");
  expect(second).toHaveTextContent("It runs again when you say so.");
  expect(second).toHaveTextContent("The folder is not there any more.");
  expect(screen.queryByRole("textbox")).toBeNull();
  await expectAccessible(container);
});

it("saves what is typed, at once and without a question, and keeps times that are none of the choices (a watch)", async () => {
  const { saved, container } = show(heinzelJobs({ jobs: [view()] }));
  const box = await task();
  expect(screen.getByRole("combobox", { name: "When" })).toHaveDisplayValue("Every day at 00:25 and 07:25");
  await userEvent.type(box, " Only look.");
  fireEvent.blur(box);
  expect(await screen.findByText("Saved")).toBeVisible();
  const { when, ...rest } = job();
  const times = { at: when.times, days: when.days, first: "", last: "" };
  expect(saved).toEqual([{ session_id: pip, ...rest, task: `${job().task} Only look.`, ...times, saw: view().saved }]);
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "When" }), "Every hour");
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ every_minutes: 60, task: `${job().task} Only look.` }));
  expect(saved.at(-1)).not.toHaveProperty("at");
  await expectAccessible(container);
});

it("changes the time, the notification and Today, each with nothing beside it (a private life)", async () => {
  const { saved } = show(heinzelJobs({ jobs: [view({ job: morning() })] }));
  await task();
  expect(screen.getByRole("combobox", { name: "When" })).toHaveDisplayValue("On weekdays");
  const time = screen.getByLabelText("At");
  fireEvent.change(time, { target: { value: "06:30" } });
  fireEvent.blur(time);
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ at: ["06:30"], days: morning().when.days }));
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "When" }), "Every day");
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ at: ["06:30"], days: [] }));
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Notification" }), "None");
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ tell: "never", today: false }));
  await userEvent.click(screen.getByRole("switch", { name: "Show its report on your Today page" }));
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ tell: "never", today: true, at: ["06:30"] }));
  const thinks = screen.getByRole("combobox", { name: "How hard it thinks" });
  expect(thinks).toHaveDisplayValue("Auto");
  await userEvent.selectOptions(thinks, "Thorough");
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ thinking: "thorough", today: true }));
  await userEvent.selectOptions(thinks, "Auto");
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ thinking: null }));
});

it("gives it a job with one press, from a text and a time (leading a team)", async () => {
  const { saved } = show(heinzelJobs());
  await userEvent.click(await screen.findByRole("button", { name: "Give it a job" }));
  const form = within(screen.getByRole("form", { name: "Give it a job" }));
  expect(form.getByRole("textbox", { name: "What should Pip do?" })).toHaveFocus();
  await userEvent.click(form.getByRole("button", { name: "Give it this job" }));
  expect(form.getByText("Say what it should do.")).toBeVisible();
  expect(saved).toHaveLength(0);
  await userEvent.type(form.getByRole("textbox", { name: "What should Pip do?" }), talks().task);
  await userEvent.selectOptions(form.getByRole("combobox", { name: "When" }), "On weekdays");
  await userEvent.click(form.getByRole("button", { name: "Give it this job" }));
  await waitFor(() => expect(screen.queryByRole("form")).toBeNull());
  expect(saved).toEqual([
    {
      session_id: pip,
      job_id: "",
      title: "",
      task: talks().task,
      at: ["07:00"],
      days: ["mon", "tue", "wed", "thu", "fri"],
      first: "",
      last: "",
      tell: "every-time",
      today: false,
      thinking: null,
      saw: 0,
    },
  ]);
  expect(await screen.findByRole("heading", { name: /^Its first words/ })).toBeVisible();
  expect(await task()).toHaveValue(talks().task);
  expect(screen.getByRole("heading", { name: "Jobs" })).toHaveFocus();
});

it("keeps the words when hz did not take them, and saves them on the next press", async () => {
  let works = false;
  let kept = heinzelJobs({ jobs: [view()] });
  show(kept, {
    "/api/heinzel/save-job": async (request: Request) => {
      if (!works) return { status: 503, body: { error: "hz is away" } };
      const { task: words } = await request.clone().json();
      kept = heinzelJobs({ jobs: [view({ job: job({ task: words }) })] });
      return kept;
    },
  });
  const box = await task();
  await userEvent.clear(box);
  fireEvent.blur(box);
  expect(screen.getByText("Say what it should do.")).toBeVisible();
  await userEvent.type(box, "Look at the blog.");
  fireEvent.blur(box);
  expect(await screen.findByText("Not saved. hz is away.")).toBeVisible();
  expect(box).toHaveValue("Look at the blog.");
  works = true;
  await userEvent.click(screen.getByRole("button", { name: "Save again" }));
  expect(await screen.findByText("Saved")).toBeVisible();
});

it("keeps what the Heinzel changed in the chat while a person types something else", async () => {
  const { set, saved, client } = show(heinzelJobs({ jobs: [view({ job: morning() })] }));
  const box = await task();
  await userEvent.type(box, " Be short.");
  const earlier = morning({ when: { ...morning().when, times: ["06:00"], days: [] } });
  set(heinzelJobs({ jobs: [view({ job: earlier, saved: 8 })] }));
  await act(() => client.invalidateQueries());
  await screen.findByText("Every day at 06:00");
  fireEvent.blur(box);
  // It says which writing it began with: the time is as it was then, so for hz only the words are new.
  const words = `${morning().task} Be short.`;
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ saw: 7, at: morning().when.times, task: words }));
});

it("shows both texts when the Heinzel wrote the same words in the meantime, and writes over them on the next press", async () => {
  const theirs = view({ job: job({ task: "Only the links." }), saved: 9 });
  const error =
    "Somebody changed this in the meantime, so yours is not saved. It is now: “Only the links.”. Yours: “…”";
  const sent: Array<Record<string, unknown>> = [];
  const { set } = show(heinzelJobs({ jobs: [view()] }), {
    "/api/heinzel/save-job": async (request: Request) => {
      const body = await request.clone().json();
      sent.push(body);
      if (body.saw === 9) return set(heinzelJobs({ jobs: [view({ job: job({ task: body.task }), saved: 10 })] }));
      set(heinzelJobs({ jobs: [theirs] }));
      return { status: 409, body: { error } };
    },
  });
  const box = await task();
  await userEvent.clear(box);
  await userEvent.type(box, "Only the pictures.");
  fireEvent.blur(box);
  expect(await screen.findByRole("alert")).toHaveTextContent("It is now: “Only the links.”");
  expect(box).toHaveValue("Only the pictures.");
  await waitFor(async () => {
    if (sent.length === 1) await userEvent.click(screen.getByRole("button", { name: "Save again" }));
    expect(await screen.findByText("Saved")).toBeVisible();
  });
  expect(sent.map(({ saw, task: words }) => [saw, words])).toEqual([
    [7, "Only the pictures."],
    [9, "Only the pictures."],
  ]);
});

it("saves the last words when the page is left", async () => {
  const { saved, unmount } = show(heinzelJobs({ jobs: [view()] }));
  await userEvent.type(await task(), " Be short.");
  expect(saved).toHaveLength(0);
  unmount();
  await waitFor(() => expect(saved).toHaveLength(1));
});

it("opens a run with its report", async () => {
  const { container } = show(heinzelJobs({ jobs: [view()] }));
  await userEvent.click(await screen.findByText(/^The blog is well\. The page answers/));
  expect(await screen.findByText("The last text went out yesterday evening.")).toBeInTheDocument();
  await expectAccessible(container);
});

it("pauses, resumes and tries a job, and says why when hz refuses", async () => {
  const { calls, set } = show(heinzelJobs({ jobs: [view()] }), {
    "/api/heinzel/pause-job": () => set(heinzelJobs({ jobs: [view({ state: "paused", next_run: null })] })),
    "/api/heinzel/resume-job": () => set(heinzelJobs({ jobs: [view()] })),
    "/api/heinzel/run-job-now": { status: 400, body: { error: "This Heinzel works already" } },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Pause" }));
  const resume = await screen.findByRole("button", { name: "Resume" });
  expect(screen.queryByRole("button", { name: "Try it now" })).not.toBeInTheDocument();
  await userEvent.click(resume);
  await userEvent.click(await screen.findByRole("button", { name: "Try it now" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("It did not start. This Heinzel works already.");
  expect(await posted(calls, "/heinzel/pause-job")[0]?.json()).toEqual({ session_id: pip, job_id: "job-blog-0001" });
});

it("removes a job only after asking once", async () => {
  const { calls, set } = show(heinzelJobs({ jobs: [view()] }), {
    "/api/heinzel/remove-job": () => set(heinzelJobs()),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Remove" }));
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
  expect(screen.getByText("Saved")).toBeVisible();
  expect(posted(calls, "/heinzel/set-role")).toHaveLength(2);
  expect(await posted(calls, "/heinzel/set-role")[0]?.json()).toMatchObject({ saw: "" });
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

it("says once that its jobs wait for an AI it can work through, and promises no next run", async () => {
  const problem = "Heinzels can't work through Codex yet. Choose another AI in Settings, AI.";
  show(heinzelJobs({ jobs: [view()], problem }));
  expect(await screen.findByText(problem)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Open Settings, AI" })).toHaveAttribute(
    "href",
    expect.stringMatching(/settings=ai$/),
  );
  expect(screen.queryByText(/^Runs next/)).not.toBeInTheDocument();
});

it("lets a retired Heinzel's jobs be read and changes nothing of them", async () => {
  show(heinzelJobs({ jobs: [view({ next_run: null })] }), {}, true);
  expect(await screen.findByText(job().task)).toBeVisible();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("button", { name: /Give it a job|Pause|Remove|Try it now/ })).toBeNull();
});
