// What a person changes of a job on the Heinzel's page: its words and times, which save themselves, its runs, and what it
// is there for. Three cases, each on made-up data: a watch over a project, a private life, leading a team.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import type { HeinzelJob, HeinzelJobs } from "@/heinzel/jobs/types";
import { posted, renderPage } from "@/test/heinzelPage";
import { heinzelJobs, inFolder, job, morning, pip, reads, run, talks, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { HelpsWith } from "./HelpsWith";
import { Timetable } from "./Timetable";

type Saved = {
  session_id: string;
  at?: string[];
  days?: string[];
  every_minutes?: number;
  first?: string;
  last?: string;
  of_month?: string[];
  not_after?: string;
} & Omit<HeinzelJob, "when">;

/** The two parts of the page that show and change them. */
function Page({ retired }: { retired: boolean }) {
  const jobs = useHeinzelJobs(pip).data;
  if (!jobs) return null;
  return (
    <>
      <HelpsWith sessionId={pip} name="Pip" role={jobs.role} fixed={retired} />
      <Timetable sessionId={pip} name="Pip" jobs={jobs} retired={retired} />
    </>
  );
}

/** hz as it keeps jobs: a saved one replaces the one with its id, and a new one gets an id. */
function show(start: HeinzelJobs, more: Record<string, unknown> = {}, retired = false) {
  let now = start;
  const set = (next: HeinzelJobs) => {
    now = next;
    return next;
  };
  const saved: Saved[] = [];
  const api = mockApi({
    "/api/heinzel/own-schedule": { session_id: pip, entries: [], today: 0, a_day: 48, last_run: "", works: false },
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/job-runs": [run()],
    "/api/heinzel/save-job": async (request: Request) => {
      const body = (await request.clone().json()) as Saved;
      saved.push(body);
      const {
        session_id: _,
        at = [],
        days = [],
        every_minutes = null,
        first,
        last,
        of_month: month,
        not_after: latest,
        ...rest
      } = body;
      const when = {
        times: at,
        days,
        every_minutes,
        first: first || null,
        last: last || null,
        not_after: latest || null,
        of_month: month?.[0] === "none" ? null : month,
      } as HeinzelJob["when"];
      const kept = { ...rest, when, job_id: rest.job_id || "job-new", title: rest.title || "Its first words" };
      const jobs = now.jobs.some((one) => one.job.job_id === kept.job_id)
        ? now.jobs.map((one) => (one.job.job_id === kept.job_id ? { ...one, job: kept } : one))
        : [...now.jobs, view({ job: kept, last_run: null })];
      return set({ ...now, jobs });
    },
    ...more,
  });
  const page = renderPage(<Page retired={retired} />);
  return { set, saved, ...api, ...page };
}
const row = (title = "Look after the blog") => screen.findByRole("button", { name: title, expanded: false });
/** Its words stand behind a press on its name. */
async function task(title?: string) {
  await userEvent.click(await row(title));
  return screen.findByRole("textbox", { name: "What should Pip do?" });
}

it("shows each job with its times, how it stands and the last report's first line", async () => {
  const backup = view({
    job: job({ job_id: "job-2", title: "Watch the backup" }),
    state: "paused",
    next_run: null,
    last_run: run({ outcome: "failed", reason: "The folder is not there any more." }),
  });
  const { container } = show(heinzelJobs({ jobs: [view(), backup] }));
  await row();
  const [first, second, ...rest] = screen.getAllByRole("listitem");
  expect(rest).toHaveLength(0);
  expect(first).toHaveTextContent("Every day at 00:25 and 07:25");
  expect(first).toHaveTextContent(/The blog is well\. The page answers, and all 212 links work\./);
  expect(first).not.toHaveTextContent("The last text went out");
  expect(second).toHaveTextContent("Off until you switch it on");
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
  // What it runs on and what stands fixed are not said, for nobody chose them here: hz leaves both as they are.
  const { when, runs_on: _, setup: __, ...rest } = job();
  const times = { at: when.times, days: when.days, first: "", last: "", of_month: ["none"], not_after: "" };
  expect(saved).toEqual([
    { session_id: pip, ...rest, task: `${job().task} Only look.`, ...times, skill: "", saw: view().saved },
  ]);
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "When" }), "Every hour");
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ every_minutes: 60, task: `${job().task} Only look.` }));
  expect(saved.at(-1)).not.toHaveProperty("at");
  await expectAccessible(container);
});

it("changes the time, the notification and Today, each with nothing beside it (a private life)", async () => {
  const { saved } = show(heinzelJobs({ jobs: [view({ job: morning() })] }));
  await task("Prepare my day");
  expect(screen.getByRole("combobox", { name: "When" })).toHaveDisplayValue("Monday to Friday");
  const time = screen.getByLabelText("At");
  fireEvent.change(time, { target: { value: "06:30" } });
  fireEvent.blur(time);
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ at: ["06:30"], days: morning().when.days }));
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "When" }), "Every day");
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ at: ["06:30"], days: [] }));
  await userEvent.selectOptions(
    screen.getByRole("combobox", { name: "Tells you" }),
    "Without a notification, in the chat",
  );
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ tell: "never", today: false }));
  await userEvent.click(screen.getByRole("switch", { name: "Also show it on my Today page" }));
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ tell: "never", today: true, at: ["06:30"] }));
});

it("puts a job on a day of the month with a latest start, and neither is lost by another change", async () => {
  const { saved } = show(heinzelJobs({ jobs: [view({ job: morning() })] }));
  await task("Prepare my day");
  const when = screen.getByRole("combobox", { name: "When" });
  await userEvent.selectOptions(when, "Once a month");
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ at: ["07:00"], days: [], of_month: ["1"], not_after: "" }));
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "On" }), "the last day");
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ of_month: ["last"] }));
  await userEvent.click(screen.getByText("Short name, latest start, and what it runs on"));
  const latest = screen.getByLabelText("If missed, start no later than");
  fireEvent.change(latest, { target: { value: "09:00" } });
  fireEvent.blur(latest);
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ of_month: ["last"], not_after: "09:00" }));
  fireEvent.change(screen.getByLabelText("At"), { target: { value: "06:30" } });
  fireEvent.blur(screen.getByLabelText("At"));
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ at: ["06:30"], of_month: ["last"], not_after: "09:00" }));
  await userEvent.selectOptions(when, "Every hour");
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ every_minutes: 60, of_month: ["none"], not_after: "" }));
  expect(screen.queryByLabelText("If missed, start no later than")).toBeNull();
});

it("keeps days of the month that are none of the choices, and says what stands fixed for each run", async () => {
  const fixed = job({
    when: { ...morning().when, days: [], of_month: ["last fri"], not_after: "09:00" },
    setup: { fixed: [{ name: "REHEARSAL", value: "1" }], ask_first: "tools/may-run" },
  });
  const { saved, container } = show(heinzelJobs({ jobs: [view({ job: fixed })] }));
  expect(await screen.findByText(/On the last Friday of each month, if missed not after 09:00/)).toBeVisible();
  const box = await task();
  expect(screen.getByRole("combobox", { name: "When" })).toHaveDisplayValue(
    "On the last Friday of each month at 07:00",
  );
  const stands = screen.getByRole("region", { name: "Fixed for each run" });
  expect(stands).toHaveTextContent("REHEARSAL=1");
  expect(stands).toHaveTextContent("If it says no, the run is left out:tools/may-run");
  expect(stands).toHaveTextContent("tell Pip in the chat");
  await userEvent.type(box, " Only look.");
  fireEvent.blur(box);
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ of_month: ["last fri"], not_after: "09:00" }));
  expect(saved.at(-1)).not.toHaveProperty("fixed"); // left out: hz keeps it
  await expectAccessible(container);
});

it("gives it a job with one press, from a text and a time (leading a team)", async () => {
  const { saved } = show(heinzelJobs());
  await userEvent.click(await screen.findByRole("button", { name: "Add one" }));
  const form = within(screen.getByRole("form", { name: "Something new" }));
  expect(form.getByRole("textbox", { name: "What should Pip do?" })).toHaveFocus();
  await userEvent.click(form.getByRole("button", { name: "Switch it on" }));
  expect(form.getByText("Say what it should do.")).toBeVisible();
  expect(saved).toHaveLength(0);
  await userEvent.type(form.getByRole("textbox", { name: "What should Pip do?" }), talks().task);
  await userEvent.selectOptions(form.getByRole("combobox", { name: "When" }), "Monday to Friday");
  await userEvent.click(form.getByRole("button", { name: "Switch it on" }));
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
      of_month: ["none"],
      not_after: "",
      tell: "every-time",
      today: false,
      with_sound: false,
      thinking: null,
      skill: "",
      saw: 0,
    },
  ]);
  expect(await screen.findByRole("button", { name: "Its first words", expanded: true })).toBeVisible();
  expect(screen.getByRole("textbox", { name: "What should Pip do?" })).toHaveValue(talks().task);
  expect(screen.getByRole("heading", { name: "What Pip does by itself" })).toHaveFocus();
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
  const box = await task("Prepare my day");
  await userEvent.type(box, " Be short.");
  const earlier = morning({ when: { ...morning().when, times: ["06:00"], days: [] } });
  set(heinzelJobs({ jobs: [view({ job: earlier, saved: 8 })] }));
  await act(() => client.invalidateQueries());
  await screen.findByRole("button", { name: "06:00, change the time of Prepare my day" });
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
  await userEvent.click(await row());
  await userEvent.click(await screen.findByText(/^The blog is well\. The page answers/));
  expect(await screen.findByText("The last text went out yesterday evening.")).toBeInTheDocument();
  await expectAccessible(container);
});

it("switches a job off and on and does it now, and says why when hz refuses", async () => {
  const { calls, set } = show(heinzelJobs({ jobs: [view()] }), {
    "/api/heinzel/pause-job": () => set(heinzelJobs({ jobs: [view({ state: "paused", next_run: null })] })),
    "/api/heinzel/resume-job": () => set(heinzelJobs({ jobs: [view()] })),
    "/api/heinzel/run-job-now": { status: 400, body: { error: "This Heinzel works already" } },
  });
  await userEvent.click(await row());
  await userEvent.click(screen.getByRole("switch", { name: "Look after the blog", checked: true }));
  const off = await screen.findByRole("switch", { name: "Look after the blog", checked: false });
  expect(screen.queryByRole("button", { name: "Do it now" })).not.toBeInTheDocument();
  await userEvent.click(off);
  await userEvent.click(await screen.findByRole("button", { name: "Do it now" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("This Heinzel works already.");
  expect(await posted(calls, "/heinzel/pause-job")[0]?.json()).toEqual({ session_id: pip, job_id: "job-blog-0001" });
});

it("removes a job only after asking once", async () => {
  const { calls, set } = show(heinzelJobs({ jobs: [view()] }), {
    "/api/heinzel/remove-job": () => set(heinzelJobs()),
  });
  await userEvent.click(await row());
  await userEvent.click(screen.getByRole("button", { name: "Remove" }));
  const dialog = within(await screen.findByRole("alertdialog", { name: "Remove Look after the blog?" }));
  expect(dialog.getByRole("button", { name: "Keep it" })).toHaveFocus();
  await userEvent.click(dialog.getByRole("button", { name: "Keep it" }));
  expect(posted(calls, "/heinzel/remove-job")).toHaveLength(0);
  await userEvent.click(screen.getByRole("button", { name: "Remove" }));
  await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove" }));
  expect(
    await screen.findByText("Nothing yet. Pip only answers when you write. Try one, or tell Pip in the chat:"),
  ).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "What Pip does by itself" })).toHaveFocus();
});

it("changes what it is there for, and keeps the words when hz did not save them", async () => {
  let works = false;
  const { calls, set } = show(heinzelJobs({ role: "" }), {
    "/api/heinzel/set-role": () =>
      works ? set(heinzelJobs({ role: "Look after my blog." })) : { status: 503, body: { error: "hz is away" } },
  });
  await userEvent.click(await screen.findByRole("button", { name: "Say what Pip helps with" }));
  const field = screen.getByRole("textbox", { name: "Helps with" });
  expect(field).toHaveFocus();
  await userEvent.type(field, "Look after my blog.");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("hz is away.");
  expect(field).toHaveValue("Look after my blog.");
  works = true;
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
  expect(screen.getByText("Look after my blog.")).toBeVisible();
  expect(posted(calls, "/heinzel/set-role")).toHaveLength(2);
  expect(await posted(calls, "/heinzel/set-role")[0]?.json()).toMatchObject({ saw: "" });
});

it("leaves what it is there for as it was with Escape, wherever the focus is, and gives the focus back", async () => {
  const user = userEvent.setup();
  const { calls } = show(heinzelJobs({ session_id: pip, role: "Look after my blog.", jobs: [view()] }));
  const change = { name: "Change what Pip helps with" };
  for (const leaves of [false, true]) {
    await user.click(await screen.findByRole("button", change));
    await user.type(screen.getByRole("textbox"), " And my garden.");
    if (leaves) (document.activeElement as HTMLElement).blur(); // a press on plain text, or on a button in Safari
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.getByText(/Look after my blog\.$/)).toBeInTheDocument();
    if (!leaves) expect(screen.getByRole("button", change)).toHaveFocus();
  }
  expect(calls.some((call) => new URL(call.url).pathname.endsWith("/set-role"))).toBe(false);
});

it("lets a retired Heinzel's jobs be read and changes nothing of them", async () => {
  show(heinzelJobs({ jobs: [view({ next_run: null })] }), {}, true);
  await userEvent.click(await row());
  expect(await screen.findByText(job().task)).toBeVisible();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("switch")).toBeNull();
  expect(screen.queryByRole("button", { name: /Add with|time|Remove|Do it now/ })).toBeNull();
});

it("reads the end of a run also when the list of jobs heard of it first", async () => {
  let reads = 0;
  show(heinzelJobs({ jobs: [view()] }), {
    "/api/heinzel/job-runs": () => {
      reads += 1;
      return [reads === 1 ? run({ outcome: "running", seconds: null, report: "" }) : run()];
    },
  });
  await task();
  const said = within(screen.getByRole("region", { name: "What Pip said" }));
  expect(await said.findByText("It is working now.")).toBeVisible();
  expect(await said.findByText(/The blog is well\./, undefined, { timeout: 5_000 })).toBeVisible();
  expect(said.queryByText("It is working now.")).toBeNull();
});

it("stops a run in a folder with one press, and offers that for no other run", async () => {
  const working = view({ last_run: run({ outcome: "running", report: "", seconds: null }) });
  const answer = { session_id: pip, request_id: run().run_id, stopping: true, answer: null, finishing: [] };
  const stop = { "/api/heinzel/stop-chat-turn": answer, "/api/heinzel/job-runs": () => [working.last_run] };
  const { calls, unmount } = show(heinzelJobs({ jobs: [working], access: inFolder() }), stop);
  await userEvent.click(await row());
  await userEvent.click(await screen.findByRole("button", { name: "Stop" }));
  expect(await screen.findByRole("button", { name: "Stopping …" })).toBeDisabled();
  const [call] = calls.filter(({ url }) => url.endsWith("/heinzel/stop-chat-turn"));
  expect(await call?.json()).toEqual({ session_id: pip, request_id: run().run_id });
  unmount();
  show(heinzelJobs({ jobs: [working], access: reads("calendar") }), stop);
  await userEvent.click(await row());
  expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
});
