// A task on a trigger (ADR 0264): its sentence, its expression with the values, the one toggle, and the cards. Made up.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { JobParts } from "@/heinzel/jobs/JobAsk";
import type { HeinzelJob } from "@/heinzel/jobs/types";
import { jobWhen, timeWords } from "@/heinzel/jobs/when";
import type { OwnTime } from "@/heinzel/own/queries";
import { comings } from "@/heinzel/own/WhenItComes";
import { Timetable } from "@/heinzel/page/Timetable";
import { posted, renderPage } from "@/test/heinzelPage";
import { heinzelJobs, job, pip, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import type { TaskRule } from "./queries";
import { entryName, linesOf, lineWords, type Rule, turned } from "./words";

const EN = "when it is below 0 °C at home (until above 2 °C), and also you are not at work";
const DE = "wenn es zuhause unter 0 °C (bis über 2 °C) ist und du nicht bei der Arbeit bist";
const rule = {
  when: {},
  wake: "true",
  said: { en: EN, de: DE, expression: "degrees at Home less 0, back 2\nAND NOT near at Work is yes" },
} as unknown as Rule;
const none = { times: [], days: [], every_minutes: null, first: null, last: null, but: null };
const frost = (more: Partial<HeinzelJob["when"]> = {}) =>
  job({
    title: "Warn me about frost",
    task: "Tell me to bring the plants in.",
    when: { ...none, rule, ...more } as HeinzelJob["when"],
  });
const entry = (more: Partial<OwnTime> = {}): OwnTime => ({
  ...{ entry_id: "own-frost", line: `Sagt dir, dass es friert und die Pflanzen rein müssen, ${EN}`, prompt: "Look." },
  ...{ state: "on", next_at: null, done: 0, by_person: false, after_reading: false, standing: false },
  ...{ rule, can_switch: true, with_sound: null, runs_on: null },
  ...more,
});

const part = {
  known: true,
  why: "",
  since: "2026-03-04T06:25:00Z",
  looked_at: "2026-03-04T07:00:00Z",
  next_look: null,
};
const shown = (more: Partial<TaskRule> = {}): TaskRule => ({
  ...{ session_id: pip, task_id: "job-blog-0001", title: "Warn me about frost", runs_on: "trigger", active: true },
  ...{ switched_off: false, sentence: rule.said as TaskRule["sentence"], wake: "true", outcome: null, since: null },
  lines: [
    { depth: 0, text: "degrees at Home less 0, back 2", part: { ...part, value: "-2 °C", holds: true } },
    { depth: 0, text: "AND NOT near at Work is yes", part: { ...part, value: "no", holds: false } },
    {
      ...{ depth: 0, text: "AND network is yes" },
      part: { ...part, known: false, value: "", holds: null, why: "no answer", since: null },
    },
  ],
  looked_at: "2026-03-04T07:00:00Z",
  changes: [
    {
      at: "2026-03-04T06:25:00Z",
      late: false,
      became: true,
      because: ["degrees at Home: -2 °C"],
      woken: true,
      why: "",
    },
    { at: "2026-03-03T06:25:00Z", late: true, became: true, because: [], woken: false, why: "the task was paused" },
  ],
  text: "all of it as text",
  ...more,
});

const show = (jobs: HeinzelJob[], own: OwnTime[], answers: Record<string, unknown> = {}) => ({
  ...mockApi({
    "/api/heinzel/jobs": heinzelJobs({ jobs: jobs.map((one) => view({ job: one, next_run: null })) }),
    "/api/heinzel/own-schedule": { session_id: pip, entries: own, today: 0, a_day: 48, last_run: "", works: false },
    "/api/heinzel/task-rule": shown(),
    "/api/heinzel/task-runs-on": { session_id: pip, task_id: "job-blog-0001", runs_on: "schedule", says: "" },
    ...answers,
  }),
  ...renderPage(
    <Timetable
      sessionId={pip}
      name="Pip"
      jobs={heinzelJobs({ jobs: jobs.map((one) => view({ job: one, next_run: null })) })}
    />,
  ),
});
const openJob = () => userEvent.click(screen.getByRole("button", { name: /^Warn me about frost/ }));

beforeEach(() => {
  localStorage.clear();
  sessionStorage.setItem("hz.token", "test-token");
});

it("says the rule in the language of the task, wherever its time would stand", () => {
  expect(jobWhen(frost())).toBe(`W${EN.slice(1)}`);
  expect(timeWords(frost(), true)).toContain(EN);
  const german = {
    ...frost(),
    title: "Frostwarnung",
    task: "Sag mir, dass die Pflanzen rein müssen und wo es friert.",
  };
  expect(jobWhen(german)).toBe(`W${DE.slice(1)}`);
  expect(lineWords(entry())).toBe(`Sagt dir, dass es friert und die Pflanzen rein müssen, ${DE}`);
  expect(entryName(entry())).toBe("Sagt dir, dass es friert und die Pflanzen rein müssen");
  expect(lineWords({ line: "Looks at the bins, every day at 07:00" })).toBe("Looks at the bins, every day at 07:00");
  const rows = comings([view({ job: frost(), next_run: null })], [entry()], "Europe/Berlin");
  expect(rows.map(({ trigger }) => trigger)).toEqual([true, true]);
  expect(rows.find(({ kind }) => kind === "job")?.note).toBe(`W${EN.slice(1)}`);
});

it("reads the expression a line at a time, and knows which part a NOT turns", () => {
  const nested = { ...rule, said: { en: "", de: "", expression: "(\n  a is 1\n  OR NOT b is 2\n)" } } as Rule;
  expect(linesOf(nested).map(({ depth, text }) => [depth, text])).toEqual([
    [0, "("],
    [1, "a is 1"],
    [1, "OR NOT b is 2"],
    [0, ")"],
  ]);
  expect(["NOT a", "AND NOT a", "AND note is NOT x"].map(turned)).toEqual([true, true, false]);
});

it("shows the rule on a press: each part with its value, the whole, and why it did not run", async () => {
  const { container, calls } = show([frost()], []);
  await openJob();
  expect(calls.some(({ url }) => url.includes("task-rule"))).toBe(false); // read only once it is open
  await userEvent.click(screen.getByRole("button", { name: "Show the rule: Warn me about frost" }));
  expect(await screen.findByText(/^Now -2 °C: true, since on 4 March at 07:25$/)).toBeVisible();
  expect(screen.getByText(/^Now no: not true, so with NOT it counts, since/)).toBeVisible();
  expect(screen.getByText("Not known: no answer")).toBeVisible();
  expect(screen.getByText("Not known yet")).toBeVisible();
  expect(screen.getByText("On 4 March at 07:25: became true. It ran.")).toBeVisible();
  expect(
    screen.getByText("At the latest on 3 March at 07:25: became true. It did not run: the task was paused."),
  ).toBeVisible();
  await expectAccessible(container);
  const user = userEvent.setup(); // it brings a clipboard
  const write = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
  await user.click(screen.getByRole("button", { name: "Copy the rule" }));
  expect(write).toHaveBeenCalledWith("all of it as text");
  expect(await screen.findByText("Copied")).toBeVisible();
});

it("says that it does not run while triggers are off, and that hz does not look while it is paused", async () => {
  const { unmount } = show([frost()], [], { "/api/heinzel/task-rule": shown({ switched_off: true }) });
  await openJob();
  await userEvent.click(screen.getByRole("button", { name: /^Show the rule/ }));
  expect(await screen.findByText(/switched off in Settings/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Open Settings" })).toBeVisible();
  unmount();
  show([frost()], [], { "/api/heinzel/task-rule": shown({ active: false }) });
  await openJob();
  await userEvent.click(screen.getByRole("button", { name: /^Show the rule/ }));
  expect(await screen.findByText("It is paused, so hz does not look now.")).toBeVisible();
});

it("refuses the rule of another task", async () => {
  show([frost()], [], { "/api/heinzel/task-rule": shown({ task_id: "other" }) });
  await openJob();
  await userEvent.click(screen.getByRole("button", { name: /^Show the rule/ }));
  expect(await screen.findByText("The rule could not be read.")).toBeVisible();
});

it("turns a task to the side it had before at one press, and offers no times beside a trigger", async () => {
  const { calls } = show([frost({ aside: { schedule: { times: ["07:00"] }, rule: null } })], []);
  await openJob();
  expect(screen.queryByLabelText("When")).toBeNull();
  const toggle = within(screen.getByRole("radiogroup", { name: "Runs" }));
  expect(toggle.getByRole("radio", { name: "On a trigger" })).toBeChecked();
  await userEvent.click(toggle.getByRole("radio", { name: "On a trigger" }));
  expect(posted(calls, "/api/heinzel/task-runs-on")).toHaveLength(0);
  await userEvent.click(toggle.getByRole("radio", { name: "On a schedule" }));
  await waitFor(() => expect(posted(calls, "/api/heinzel/task-runs-on")).toHaveLength(1));
  expect(await posted(calls, "/api/heinzel/task-runs-on")[0]?.clone().json()).toMatchObject({
    task_id: "job-blog-0001",
    side: "schedule",
  });
});

it("says what became of the end of a task when the toggle turns it", async () => {
  const says = "Its end had passed, so it has none now: on 2 January at 23:59.";
  show([frost({ aside: { schedule: { times: ["07:00"] }, rule: null } })], [], {
    "/api/heinzel/task-runs-on": { session_id: pip, task_id: "job-blog-0001", runs_on: "schedule", says },
  });
  await openJob();
  await userEvent.click(screen.getByRole("radio", { name: "On a schedule" }));
  expect(await screen.findByText(says)).toBeVisible();
});

it("begins the sentence in the chat for a side the task never had, and changes nothing itself", async () => {
  const { calls } = show([job({ title: "Water the garden" })], []);
  await userEvent.click(screen.getByRole("button", { name: /^Water the garden/ }));
  await userEvent.click(screen.getByRole("radio", { name: "On a trigger" }));
  expect(JSON.stringify({ ...sessionStorage })).toContain("Run “Water the garden” on a trigger instead: when ");
  expect(posted(calls, "/api/heinzel/task-runs-on")).toHaveLength(0);
});

it("runs an entry of its own schedule at a press, and says what came of it", async () => {
  const ran = { run_id: "run-1", job_id: "own-frost", outcome: "done", report: "No frost.", reason: "" };
  const { calls } = show([], [entry()], { "/api/heinzel/run-own-entry-now": ran });
  await userEvent.click(await screen.findByText(/^Sagt dir, dass es friert/));
  await userEvent.click(screen.getByRole("button", { name: /^Do it now: / }));
  expect(await screen.findByText("No frost.")).toBeVisible();
  expect(posted(calls, "/api/heinzel/run-own-entry-now")).toHaveLength(1);
});

it("has the sentence and the expression on the card of a changed job", async () => {
  renderPage(
    <JobParts
      job={frost()}
      was={job({ ...frost(), when: { ...none, times: ["07:00"], of_month: null, not_after: null } })}
    />,
  );
  expect(screen.getByText(`W${EN.slice(1)}`)).toBeVisible();
  await userEvent.click(screen.getByText("Show the rule"));
  expect(screen.getByText("AND NOT near at Work is yes")).toBeVisible();
  expect(screen.getByText("The values stand here once you said yes.")).toBeVisible();
});
