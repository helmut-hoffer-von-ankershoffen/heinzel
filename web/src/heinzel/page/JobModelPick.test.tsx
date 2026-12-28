// What a job runs on, chosen on its page (ADR 0227): the simple choices say which model they mean, a model can be named,
// and what costs clearly more is said and pressed before anything is saved.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import type { SchemaJobModelView, SchemaRanOn, SchemaTalkOffer } from "@/api/schema";
import { JobAsk } from "@/heinzel/jobs/JobAsk";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import type { HeinzelAsk, HeinzelJob } from "@/heinzel/jobs/types";
import { renderPage } from "@/test/heinzelPage";
import { heinzelJobs, job, pip, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { Timetable } from "./Timetable";

const TITLES = { haiku: "Haiku 5.5", sonnet: "Sonnet 5.6", opus: "Opus 5.6", fable: "Fable 5.2" };
type Name = keyof typeof TITLES;
const EFFORTS = [
  { effort: "low", title: "Low" },
  { effort: "high", title: "High" },
] as const;
const on = (model: Name, effort: "low" | "medium" | "high" | null = null): SchemaRanOn => ({
  model,
  title: TITLES[model],
  effort,
  effort_title: effort && { low: "Low", medium: "Medium", high: "High" }[effort],
});
const offer = (model: Name): SchemaTalkOffer => ({
  model,
  title: TITLES[model],
  line: `What ${TITLES[model]} is good for.`,
  efforts: [...EFFORTS],
  usual_effort: "low",
  usable: true,
  why_not: "",
});
const DEAR = "This job will cost clearly more than now. Opus 5.6 costs about 5 times as much as Haiku 5.5.";
const answer = (more: Partial<SchemaJobModelView> = {}): SchemaJobModelView => ({
  models: [offer("fable"), offer("opus"), offer("sonnet"), offer("haiku")],
  simple: [
    { thinking: null, runs_on: on("haiku") },
    { thinking: "quick", runs_on: on("haiku", "low") },
    { thinking: "normal", runs_on: on("sonnet", "medium") },
    { thinking: "thorough", runs_on: on("opus", "high") },
  ],
  now: on("haiku"),
  would: on("haiku"),
  costs_more: false,
  warning: "",
  instead: "",
  problem: null,
  ...more,
});

function Page() {
  const jobs = useHeinzelJobs(pip).data;
  return jobs ? <Timetable sessionId={pip} name="Pip" jobs={jobs} retired={false} /> : null;
}

/** hz with one job; what is asked for Opus is dear. */
function show(kept: Partial<HeinzelJob> = {}, more: Partial<SchemaJobModelView> = {}) {
  const saved: Record<string, unknown>[] = [];
  const looked: string[] = [];
  const now = heinzelJobs({ jobs: [view({ job: job(kept) })] });
  mockApi({
    "/api/heinzel/own-schedule": { session_id: pip, entries: [], today: 0, a_day: 48, last_run: "", works: false },
    "/api/heinzel/jobs": now,
    "/api/heinzel/job-runs": [],
    "/api/heinzel/save-job": async (request: Request) => {
      saved.push(await request.clone().json());
      return now;
    },
    "/api/heinzel/job-model": (request: Request) => {
      const asked = new URL(request.url).searchParams;
      looked.push(`${asked.get("thinking")} ${asked.get("model")} ${asked.get("effort")}`);
      const dear = asked.get("model") === "opus" || asked.get("thinking") === "thorough";
      return answer({ ...(dear && { costs_more: true, warning: DEAR, would: on("opus", "high") }), ...more });
    },
  });
  return { saved, looked, ...renderPage(<Page />) };
}

async function open() {
  await userEvent.click(await screen.findByRole("button", { name: "Look after the blog", expanded: false }));
  await userEvent.click(screen.getByText("Short name, latest start, and what it runs on"));
  return screen.findByRole("combobox", { name: "What it runs on" });
}

it("says which model each simple choice means, and asks hz only once somebody looks", async () => {
  const { looked, container } = show();
  await userEvent.click(await screen.findByRole("button", { name: "Look after the blog", expanded: false }));
  expect(looked).toEqual([]);
  await userEvent.click(screen.getByText("Short name, latest start, and what it runs on"));
  const choice = await screen.findByRole("combobox", { name: "What it runs on" });
  await waitFor(() => expect(choice).toHaveDisplayValue("Auto: Haiku 5.5"));
  expect(
    within(choice)
      .getAllByRole("option")
      .map((one) => one.textContent),
  ).toEqual([
    "Auto: Haiku 5.5",
    "Quick: Haiku 5.5 · Low",
    "Normal: Sonnet 5.6 · Medium",
    "Thorough: Opus 5.6 · High",
    "A model of your choice",
  ]);
  await expectAccessible(container);
});

it("saves at once what costs no more than now", async () => {
  const { saved } = show();
  await userEvent.selectOptions(await open(), "quick");
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ thinking: "quick", model: "", effort: null }));
  expect(screen.queryByText(DEAR)).toBeNull();
});

it("says what costs clearly more before it is saved, and leaves it on the second button", async () => {
  const { saved } = show();
  const choice = await open();
  await userEvent.selectOptions(choice, "thorough");
  expect(await screen.findByText(DEAR)).toBeVisible();
  expect(saved).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Leave it as it is" }));
  await waitFor(() => expect(choice).toHaveDisplayValue("Auto: Haiku 5.5"));
  expect(screen.queryByText(DEAR)).toBeNull();
  expect(saved).toEqual([]);
  await userEvent.selectOptions(choice, "thorough");
  await userEvent.click(await screen.findByRole("button", { name: "Use it all the same" }));
  await waitFor(() => expect(saved).toHaveLength(1));
  expect(saved[0]).toMatchObject({ thinking: "thorough", model: "" });
});

it("takes a model and an effort by name", async () => {
  const { saved, container } = show();
  await userEvent.selectOptions(await open(), "named");
  await userEvent.click(await screen.findByRole("radio", { name: /Opus 5\.6/ }));
  await userEvent.click(await screen.findByRole("button", { name: "Use it all the same" }));
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ thinking: null, model: "opus", effort: null }));
  await expectAccessible(container);
});

it("the row says a chosen model before anybody opens it, and nothing where hz chooses", async () => {
  show({ runs_on: { model: "opus", effort: "high", access: null, title: "Opus 5.6" } });
  expect(await screen.findByText("Runs on Opus 5.6 · High")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Look after the blog", expanded: false }));
  expect(screen.queryByText("Runs on Opus 5.6 · High")).toBeNull();
});

it("says when the chosen model is gone, and what does it now", async () => {
  const gone = "Osprey 1 is not offered any more, so it runs on Sonnet 5.6, high.";
  show({ runs_on: { model: "osprey", effort: "high", access: null, title: "Osprey 1" } }, { instead: gone });
  await open();
  expect(await screen.findByText(gone)).toBeVisible();
});

it("waits for the press when hz can't say what the job runs on", async () => {
  const problem = "Claude Code is not signed in.";
  const { saved } = show({}, { problem, models: [], simple: [], now: null, would: null, costs_more: false });
  await userEvent.selectOptions(await open(), "thorough");
  expect(await screen.findByText("hz can't say now whether this costs more than before.")).toBeVisible();
  expect(screen.getByText(problem)).toBeVisible();
  expect(saved).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Use it all the same" }));
  await waitFor(() => expect(saved).toHaveLength(1));
  expect(saved[0]).toMatchObject({ thinking: "thorough" });
});

it("a model chosen for another AI can be chosen again for the one it has now", async () => {
  const instead = "Opus 5.6 was chosen for another AI than this Heinzel has now, so it runs on Haiku 5.5.";
  const { saved } = show({ runs_on: { model: "opus", effort: null, access: "key", title: "Opus 5.6" } }, { instead });
  await open();
  expect(await screen.findByRole("radio", { name: /Haiku 5\.5/ })).toBeChecked();
  await userEvent.click(screen.getByRole("radio", { name: /Opus 5\.6/ }));
  await userEvent.click(await screen.findByRole("button", { name: "Use it all the same" }));
  await waitFor(() => expect(saved.at(-1)).toMatchObject({ model: "opus" }));
});

it("a card names both models and what a yes would cost", async () => {
  show();
  const ask = {
    ask_id: "ask-1",
    session_id: pip,
    was: job(),
    job: job({ runs_on: { model: "opus", effort: "high", access: null, title: "Opus 5.6" } }),
  } as unknown as HeinzelAsk;
  renderPage(<JobAsk ask={ask} job={ask.job as HeinzelJob} name="Pip" look={{}} busy={false} onAnswer={() => {}} />);
  expect(await screen.findByText(DEAR)).toBeVisible();
  expect(screen.getByText("Opus 5.6 · High")).toBeVisible();
});
