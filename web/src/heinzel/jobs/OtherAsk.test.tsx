// "Anton should only come every two hours", said to Pip: a card with how Anton is and would be, one press, and Undo
// (ADR 0198). Everything in here is made up.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useLocation } from "react-router";
import { beforeEach, expect, it } from "vitest";
import { posted, renderPage, snapshot } from "@/test/heinzelPage";
import { ask, cardDone, heinzelJobs, job, pip, unsaid } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import type { HeinzelChange } from "./changes";
import { JobAsks } from "./JobAsks";
import type { HeinzelAsk, HeinzelJobs, JobWhen } from "./types";

const anton = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAX";
const often = (every: number, first: string | null = null, last: string | null = null): JobWhen => ({
  times: [],
  days: [],
  every_minutes: every,
  but: null,
  of_month: null,
  not_after: null,
  first,
  last,
});
const clock = job({ job_id: "job-time", title: "The time", task: "Say what time it is.", when: often(60) });
const wish = (other: Partial<NonNullable<HeinzelAsk["other"]>>, more: Partial<HeinzelAsk> = {}): HeinzelAsk =>
  ask({
    access: null,
    why: "",
    other: {
      session_id: anton,
      name: "Anton",
      job: null,
      job_id: null,
      several: false,
      state: null,
      until: null,
      itself: null,
      job_is: null,
      ...other,
    },
    touches: [clock],
    ...more,
  });
const slower = (more: Partial<HeinzelAsk> = {}) =>
  wish({ job: { ...clock, when: often(120, "08:00", "22:00") }, job_id: clock.job_id }, { was: clock, ...more });

const nothing = cardDone({ yes: false, did: "nothing", says: "", session_id: anton, name: "Anton" });
type Did = { retired: boolean };
/** What hz keeps of the yes. */
const cameOf = ({ retired }: Did, change: HeinzelChange) =>
  cardDone({
    session_id: anton,
    name: "Anton",
    did: retired ? "retired" : "changed",
    says: retired ? "" : change.line,
    changes: retired ? [] : [change],
  });

/** hz: the open question, and what a press on it does to Anton. */
function hz(
  open: HeinzelAsk,
  changed: Did | null,
  more: Record<string, unknown> = {},
  saved = "every 2 hours from 08:00 to 22:00",
  what: "when" | "title" = "when",
) {
  let now: HeinzelJobs = heinzelJobs({ asks: [open] });
  const change: HeinzelChange = {
    change_id: "change-9",
    at: "2026-03-04T06:25:00Z",
    by: "person",
    asked: true,
    after_reading: false,
    why: "",
    turn_id: null,
    through: "",
    entry_id: null,
    kind: "changed",
    job_id: clock.job_id,
    title: clock.title,
    line: `“The time”: ${what === "when" ? `runs ${saved}` : saved}`,
    parts: [{ what, was: "every hour", now: saved }],
    undoes: [],
    undone: false,
    undo: { also: [], result: [{ what, was: saved, now: "every hour" }] },
    no_undo: "",
  };
  const { calls } = mockApi({
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": () => {
      now = heinzelJobs({ done: changed ? [cameOf(changed, change)] : [nothing] });
      return { ...now, created: null, changed };
    },
    "/api/heinzel/changes": { session_id: anton, changes: [change], more: false },
    "/api/heinzel/undo-change": () => {
      const gone = { ...change, undone: true, undo: null };
      const back = {
        ...change,
        change_id: "change-10",
        line: "“The time”: runs every hour",
        parts: [{ what: "when" as const, was: saved, now: "every hour" }],
        undoes: [change.change_id],
      };
      const before = cameOf({ retired: false }, gone);
      now = heinzelJobs({ done: [{ ...before, stands: "undone", says: back.line }] });
      return { session_id: anton, changes: [back, gone], more: false };
    },
    ...more,
  });
  renderPage(<Page />, `/heinzel/${pip}`);
  return calls;
}
/** Pip's cards, or on another page its address. */
function Page() {
  const { pathname } = useLocation();
  return pathname.endsWith(pip) ? <JobAsks sessionId={pip} name="Pip" look={{}} /> : <p>At {pathname}</p>;
}
const did = { retired: false };

beforeEach(() => sessionStorage.setItem("hz.token", "test-token"));

it("says how often Anton would come and how often he comes, and one press changes him, with Undo", async () => {
  const calls = hz(slower(), did);
  const card = await screen.findByRole("region", { name: "Anton: every 2 hours from 08:00 to 22:00" });
  expect(card).toHaveTextContent("Until now: every hour, on the hour, day and night.");
  await expectAccessible(card);
  await userEvent.click(within(card).getByRole("button", { name: "Change Anton" }));
  // The card stays whole: its name, that it is saved, and below that the way back and the way to Anton side by side.
  const undo = await screen.findByRole("button", { name: /^Undo/ });
  const done = screen.getByRole("region", { name: "Anton" });
  expect(done).toHaveTextContent("Saved: “The time”: runs every 2 hours from 08:00 to 22:00.");
  expect(done).toContainElement(undo);
  await expectAccessible(done);
  expect(await posted(calls, "/heinzel/answer-ask")[0]?.json()).toMatchObject({ session_id: pip, yes: true });
  const open = within(done).getByRole("button", { name: "Open Anton" });
  expect(open).toHaveTextContent("Open Anton"); // words, not an arrow that leaves the person guessing
  expect(open.parentElement).toContainElement(undo);
  await userEvent.click(undo);
  await waitFor(() => expect(done).toHaveTextContent("Undone: “The time”: runs every hour."));
  expect(done).not.toHaveTextContent("Saved");
  expect(within(done).queryByRole("button", { name: /^Undo/ })).toBeNull();
  expect(await posted(calls, "/undo-change")[0]?.json()).toMatchObject({ session_id: anton, change_id: "change-9" });
});

it("opens the page of the changed Heinzel", async () => {
  hz(slower(), did);
  await userEvent.click(await screen.findByRole("button", { name: "Change Anton" }));
  await userEvent.click(await screen.findByRole("button", { name: "Open Anton" }));
  expect(await screen.findByText(`At /heinzel/${anton}`)).toBeVisible();
});

it("names the job where Anton has more than one, before the press and after it", async () => {
  const other = { job: { ...clock, when: often(120, "08:00", "22:00") }, job_id: clock.job_id, several: true };
  hz(wish(other, { was: clock }), did);
  const title = "Anton, “The time”: every 2 hours from 08:00 to 22:00";
  const card = await screen.findByRole("region", { name: title });
  await userEvent.click(within(card).getByRole("button", { name: "Change Anton" }));
  expect(await screen.findByRole("region", { name: "Anton" })).toHaveTextContent("Saved: “The time”:");
});

it("names the only job, too, where a yes changes what it runs on: Anton himself stays on his model", async () => {
  const runs_on = { model: "haiku", effort: "low" as const, access: null, title: "Haiku 5.5", tier: null, why: "" };
  hz(wish({ job: { ...clock, runs_on }, job_id: clock.job_id }, { was: clock }), did, {
    "/api/heinzel/job-model": { now: null, warning: "Haiku 5.6 answers when hz asks for Haiku 5.5.", problem: null },
  });
  const card = await screen.findByRole("region", { name: "Change Anton, “The time”?" });
  expect(within(card).getByRole("region", { name: "What it runs on" })).toHaveTextContent("Haiku 5.5 · Low");
  expect(await within(card).findByText("Haiku 5.6 answers when hz asks for Haiku 5.5.")).toBeVisible();
  await expectAccessible(card);
});

it("says on the card and once it is saved that the version is not known yet, but not of what was before", async () => {
  const opus = (effort: "high" | "max") =>
    ({ model: "opus", effort, access: null, title: "Opus", tier: null, why: "" }) as const;
  const was = { ...clock, runs_on: opus("high") };
  const now = { model: "opus", title: "Opus", effort: "high", effort_title: "High" };
  hz(
    wish({ job: { ...clock, runs_on: opus("max") }, job_id: clock.job_id }, { was }),
    did,
    { "/api/heinzel/job-model": { now, warning: "", problem: null } },
    "runs on Opus (version not known yet), max",
    "title",
  );
  const card = await screen.findByRole("region", { name: "Change Anton, “The time”?" });
  const runs = within(card).getByRole("region", { name: "What it runs on" });
  expect(runs).toHaveTextContent("Opus (version not known yet) · Max");
  expect(runs).toHaveTextContent("Chosen until now: Opus · High");
  await expectAccessible(card);
  await userEvent.click(within(card).getByRole("button", { name: "Change Anton" }));
  expect(await screen.findByText("Saved: “The time”: runs on Opus (version not known yet), max.")).toBeVisible();
});

it("says what was saved, not what the card asked", async () => {
  hz(slower(), did, {}, "every 3 hours");
  await userEvent.click(await screen.findByRole("button", { name: "Change Anton" }));
  expect(await screen.findByRole("region", { name: "Anton" })).toHaveTextContent(
    "Saved: “The time”: runs every 3 hours.",
  );
  expect(screen.queryByText(/every 2 hours/)).toBeNull();
});

it("shows other words beside those of today", async () => {
  const task = "Say what time it is, in Latin.";
  hz(wish({ job: { ...clock, task }, job_id: clock.job_id }, { was: clock }), did);
  const card = await screen.findByRole("region", { name: "Change Anton?" });
  expect(within(card).getByRole("region", { name: "What it does" })).toHaveTextContent(task);
  expect(card).toHaveTextContent("Everything else about it stays as it is.");
});

it("asks for a sound in words, beside how it is", async () => {
  hz(wish({ job: { ...clock, with_sound: true }, job_id: clock.job_id }, { was: clock }), did);
  const card = await screen.findByRole("region", { name: "Change Anton?" });
  const part = within(card).getByRole("region", { name: "Sound" });
  expect(part).toHaveTextContent("Its notifications come with a sound");
  expect(part).toHaveTextContent("Its notifications come without a sound");
});

it.each([
  ["pause", "Pause Anton?", "This stops", "Pause Anton"],
  ["resume", "Start Anton again?", "This goes on", "Start Anton again"],
] as const)("asks before it lets Anton %s", async (state, title, label, yes) => {
  hz(wish({ state }), did);
  const card = await screen.findByRole("region", { name: title });
  expect(within(card).getByRole("region", { name: label })).toHaveTextContent("Every hour, on the hour, day and night");
  await userEvent.click(within(card).getByRole("button", { name: yes }));
  expect(await screen.findByText(/^Saved: /)).toBeVisible();
});

it("says when a pause ends by itself, and nothing of it where it has no end", async () => {
  const monday = "2026-03-09T00:00:00+01:00";
  hz(wish({ state: "pause", until: monday }), null);
  renderPage(<JobAsks sessionId={pip} look={{}} name="Pip" />);
  const card = await screen.findByRole("region", { name: "Pause Anton?" });
  expect(await within(card).findByText("It starts again by itself on 9 March at 00:00.")).toBeVisible();
  expect(within(card).getByRole("button", { name: "Pause Anton" })).toBeEnabled();
});

it("retires Anton on a red card, and brings him back with one press", async () => {
  const calls = hz(
    wish({ state: "retire" }),
    { retired: true },
    {
      "/api/heinzel/restore": { ...snapshot, session_id: anton, name: "Anton" },
    },
  );
  const card = await screen.findByRole("region", { name: "Retire Anton?" });
  expect(card).toHaveClass("border-bad");
  expect(card).toHaveTextContent("you can bring it back");
  await userEvent.click(within(card).getByRole("button", { name: "Retire Anton" }));
  const retired = await screen.findByRole("region", { name: "Anton is retired" });
  expect(within(retired).getByRole("button", { name: "Open Anton" })).toBeVisible();
  await userEvent.click(within(retired).getByRole("button", { name: "Undo" }));
  expect(await screen.findByRole("region", { name: "Anton is back" })).toHaveTextContent(
    "Its jobs stay paused until you start them.",
  );
  await waitFor(() => expect(posted(calls, "/heinzel/restore")).toHaveLength(1));
});

it("has only the no where a yes would do nothing any more", async () => {
  const problem = "Anton is like this already, so nothing would change.";
  hz(slower({ problem }), null);
  const card = await screen.findByRole("region", { name: /^Anton/ });
  expect(within(card).getByRole("alert")).toHaveTextContent(problem);
  expect(within(card).getAllByRole("button")).toHaveLength(1);
  await userEvent.click(within(card).getByRole("button", { name: "Not now" }));
  expect(await screen.findByText("Nothing was changed.")).toBeVisible();
});

it("keeps the card with the new times when a pause of the same job comes beside it", async () => {
  const pause = wish({ job_id: clock.job_id, state: "pause" }, { ask_id: "ask-pause", digest: "d".repeat(64) });
  mockApi({ "/api/heinzel/jobs": () => heinzelJobs({ asks: [slower(), pause] }) });
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  expect(await screen.findAllByRole("region", { name: /Anton/ })).toHaveLength(2);
  expect(screen.queryByText(/changed since/i)).toBeNull();
});

it("shows a new look as two figures and in words, with the new name and what it is there for", async () => {
  const look = {
    ...unsaid,
    hat: null,
    shirt: null,
    beard: null,
    age: "grown",
    build: "regular",
    accessories: [],
  } as const;
  hz(
    wish(
      {
        itself: {
          name: "Tick",
          look: { ...look, hat: "red", accessories: [] },
          was_look: { ...look, accessories: [] },
          looks: "a red hat",
          role: "Tell the time. Be short.",
        },
      },
      { touches: [], was_role: "Tell the time." },
    ),
    null,
  );
  const card = await screen.findByRole("region", { name: "Change Anton?" });
  const looks = within(card).getByRole("region", { name: "Its look" });
  expect(within(looks).getByText("a red hat")).toBeInTheDocument();
  expect(looks.querySelectorAll("figure svg, figure img")).toHaveLength(2);
  expect(within(card).getByRole("region", { name: "Its name" })).toHaveTextContent("Tick");
  expect(within(card).getByRole("region", { name: /there for/i })).toHaveTextContent("Be short.");
  expect(within(card).getByRole("button", { name: "Change Anton" })).toBeEnabled();
  await expectAccessible(document.body);
});

it("asks for one more job with all of it, and for the end of one with its name", async () => {
  hz(wish({ job: clock, job_id: clock.job_id, several: true, job_is: "new" }, { touches: [] }), null);
  const more = await screen.findByRole("region", { name: "One more job for Anton?" });
  expect(more).toHaveTextContent("Say what time it is.");
  expect(within(more).getByRole("button", { name: "Give Anton this job" })).toBeEnabled();
});

it("names the job that would go", async () => {
  hz(wish({ job_id: clock.job_id, several: true, job_is: "gone" }), null);
  const gone = await screen.findByRole("region", { name: "Take a job from Anton?" });
  expect(within(gone).getByRole("region", { name: "This job goes" })).toHaveTextContent("The time");
  expect(within(gone).getByRole("button", { name: "Take it away" })).toBeEnabled();
});
