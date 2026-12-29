// A person sees what each job runs on, by name: in the list, on the open job, in each run, and on the cards (ADR 0256).
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { NewHeinzelCard } from "@/heinzel/jobs/NewHeinzelCard";
import type { JobRunsOn } from "@/heinzel/jobs/RunsOnLine";
import type { HeinzelJob, JobRun } from "@/heinzel/jobs/types";
import { OwnRow } from "@/heinzel/own/OwnSchedule";
import { renderPage } from "@/test/heinzelPage";
import { heinzelJobs, job, kuno, pip, run, runsOn, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { Timetable } from "./Timetable";

const WHY = "It judges what matters.";
const INSTEAD = "Sonnet 5.5 is not offered any more, so it runs on Sonnet 5.6, medium.";

async function show(on: Partial<JobRunsOn> = {}, runs: JobRun[] = [run()]) {
  mockApi({ "/api/heinzel/job-runs": runs, "/api/heinzel/own-schedule": { entries: [] } });
  const jobs = heinzelJobs({ jobs: [view({ runs_on: runsOn(on) })] });
  renderPage(<Timetable sessionId={pip} name="Pip" jobs={jobs} />);
  return screen.findByRole("listitem");
}
const open = () => userEvent.click(screen.getByRole("button", { name: "Look after the blog", expanded: false }));

it("names the model, its version and the effort of a job nobody chose one for", async () => {
  const row = await show();
  expect(within(row).getByText("Runs on Sonnet 5.6, medium")).toBeVisible();
  await expectAccessible(row);
});

it("says in hz's words what isn't known", async () => {
  const words = "Osprey (version not known yet), no effort to choose";
  expect(await show({ words, now: null })).toHaveTextContent(`Runs on ${words}`);
});

it("says why it runs on another one, and once open what was chosen and why", async () => {
  const row = await show({ instead: INSTEAD, chosen: "Sonnet 5.5, medium", why: WHY });
  expect(within(row).getByText(INSTEAD)).toBeVisible();
  expect(within(row).queryByText(/Why this one/)).toBeNull();
  await open();
  expect(within(row).getByText("Chosen for it: Sonnet 5.5, medium")).toBeVisible();
  expect(within(row).getByText(`Why this one: ${WHY}`)).toBeVisible();
});

it("says of each run what it really ran on, and nothing of one from before that was kept", async () => {
  const now = { model: "claude-sonnet-5-5", title: "Sonnet 5.5", effort: "low", effort_title: "Low" } as const;
  await show({}, [run({ ran_on: now }), run({ run_id: "run-2", ran_on: null })]);
  await open();
  for (const each of await screen.findAllByText(/today|yesterday|at \d\d:\d\d/i, { selector: "summary span" }))
    await userEvent.click(each);
  expect(await screen.findAllByText(/^Ran on/)).toHaveLength(1);
  expect(screen.getByText("Ran on Sonnet 5.5 · Low")).toBeVisible();
});

it("shows on the card of a new Heinzel what was judged and why", async () => {
  mockApi({});
  const on: HeinzelJob["runs_on"] = {
    ...{ model: "claude-haiku-4-5", title: "Haiku 4.5", effort: "low", access: "claude-code", tier: "low" },
    why: "It only counts.",
  };
  const heinzel = { ...kuno, jobs: [job({ runs_on: on })] };
  renderPage(<NewHeinzelCard heinzel={heinzel} busy={false} onAnswer={vi.fn()} />);
  expect(await screen.findByText("Runs on Haiku 4.5 · Low: It only counts.")).toBeVisible();
});

it("says on the card of a new Heinzel that the version is not known yet", async () => {
  mockApi({});
  const on = { model: "opus", title: "Opus", effort: "max", access: "claude-code", tier: null, why: "" } as const;
  const heinzel = { ...kuno, jobs: [job({ runs_on: on })] };
  renderPage(<NewHeinzelCard heinzel={heinzel} busy={false} onAnswer={vi.fn()} />);
  expect(await screen.findByText("Runs on Opus (version not known yet) · Max")).toBeVisible();
});

it("says it of what a Heinzel does by its own schedule too", async () => {
  mockApi({});
  const entry = {
    ...{ entry_id: "own-1", line: "Reminds you of the choir", prompt: "Remind them.", state: "on" as const },
    ...{ next_at: null, done: 0, by_person: false, after_reading: false, standing: false, with_sound: false },
    ...{ rule: null, can_switch: false },
    runs_on: runsOn({ words: "Haiku 4.5, low", why: "It only reminds." }),
  };
  renderPage(
    <OwnRow sessionId={pip} entry={entry} zone="Europe/Lisbon" waits={null} heading={{ current: null }} opened />,
  );
  expect(await screen.findByText("Runs on Haiku 4.5, low")).toBeVisible();
  expect(screen.getByText("Why this one: It only reminds.")).toBeVisible();
});

it("says on the closed row of its own schedule why it wakes on another one", async () => {
  mockApi({});
  const entry = {
    ...{ entry_id: "own-1", line: "Reminds you of the choir", prompt: "Remind them.", state: "on" as const },
    ...{ next_at: null, done: 0, by_person: false, after_reading: false, standing: false, with_sound: false },
    ...{ rule: null, can_switch: false },
    runs_on: runsOn({ chosen: "Sonnet 5.5, medium", instead: INSTEAD }),
  };
  renderPage(<OwnRow sessionId={pip} entry={entry} zone="Europe/Lisbon" waits={null} heading={{ current: null }} />);
  expect(await screen.findByText(INSTEAD)).toBeVisible();
  expect(screen.getByText("Chosen for it: Sonnet 5.5, medium")).not.toBeVisible();
  await userEvent.click(screen.getByText("Reminds you of the choir"));
  expect(screen.getByText("Chosen for it: Sonnet 5.5, medium")).toBeVisible();
  expect(screen.getAllByText(INSTEAD)).toHaveLength(1);
});
