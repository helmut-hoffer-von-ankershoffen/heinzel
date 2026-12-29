import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it, vi } from "vitest";
import { keys } from "@/api/keys";
import { Providers, queryClient } from "@/app/providers";
import { Timetable } from "@/heinzel/page/Timetable";
import answered from "@/test/heinzelJobsAnswer.json";
import { posted, renderPage } from "@/test/heinzelPage";
import { ask, cardDone, heinzelJobs, kuno, morning, pip, reads, suggest } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { JobAsks } from "./JobAsks";
import type { CardDone, HeinzelAsk, HeinzelJobs } from "./types";

const show = (more: Partial<Parameters<typeof JobAsks>[0]> = {}) =>
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} {...more} />);
const facts = (within_ = screen.getByRole("region", { name: "Pip asks for more access" })) =>
  within(within_)
    .getAllByRole("listitem")
    .map((item) => item.textContent);

function hz(start: HeinzelJobs, press: (body: { digest: string; yes: boolean }) => unknown) {
  let now = start;
  const api = mockApi({
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": async (request: Request) => press(await request.clone().json()),
  });
  return {
    ...api,
    set: (next: HeinzelJobs) => {
      now = next;
      return next;
    },
  };
}

const allowed = (more: Partial<CardDone> = {}) =>
  cardDone({ about: "access", says: "it may use this in its jobs", ...more });

it("asks for access with what is new, and one press allows exactly this text", async () => {
  const { calls, set } = hz(heinzelJobs({ asks: [ask()] }), () =>
    set(heinzelJobs({ access: reads("calendar"), done: [allowed()] })),
  );
  show();
  const yes = await screen.findByRole("button", { name: "Allow" });
  expect(screen.getByText(/^You asked me twice this week/)).toBeVisible();
  expect(facts()).toEqual([
    "Reads your calendars",
    "Only reads, changes and deletes nothing",
    "The text of your calendars goes to the AI it uses",
    "Each time Pip works for you, until you take it back: inside Pip, under Customize",
  ]);
  expect(screen.queryByText("New")).toBeNull();
  await userEvent.click(yes);
  expect(await screen.findByText("Saved: it may use this in its jobs.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Allow" })).toBeNull();
  const [press] = posted(calls, "/heinzel/answer-ask");
  expect(await press?.json()).toEqual({
    session_id: pip,
    ask_id: "ask-blog-0001",
    digest: "a".repeat(64),
    yes: true,
  });
  await waitFor(() => expect(screen.getByRole("region", { name: "Pip asks you" })).toHaveFocus());
});

it("tells what is new from what it has, and names what it would lose", async () => {
  const more = ask({ access: reads("calendar", "work-items"), has: reads("calendar", "mail") });
  hz(heinzelJobs({ asks: [more] }), () => null);
  show();
  const list = async (name: string) =>
    within(await screen.findByRole("list", { name }))
      .getAllByRole("listitem")
      .map((item) => item.textContent);
  expect(await list("New")).toEqual(["Reads your issues"]);
  expect(await list("It may use already")).toEqual(["Reads your calendars"]);
  expect(await list("No longer after your yes")).toEqual(["Reads your mail"]);
});

it("leaves the way the conversation and the list are kept as it is, though it only looks at them", async () => {
  hz(heinzelJobs({ asks: [ask()] }), () => null);
  const { client } = show({ refresh: "1" });
  await screen.findByRole("button", { name: "Allow" });
  const kept = (queryKey: readonly unknown[]) => client.getQueryCache().find({ queryKey, exact: true })?.options;
  // Without it a read from before a change would bring the old look back.
  expect(kept(keys.heinzel.session(pip))?.structuralSharing).toBeTypeOf("function");
  expect(kept(keys.heinzel.session(pip))?.queryFn).toBeDefined();
  expect(kept(keys.heinzel.sessions)?.queryFn).toBeDefined();
});

it("is gone after a no", async () => {
  const no = allowed({ yes: false, did: "nothing", says: "" });
  const { set } = hz(heinzelJobs({ asks: [ask()] }), () => set(heinzelJobs({ done: [no] })));
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Not now" }));
  expect(await screen.findByText("Nothing was changed.")).toBeVisible();
  expect(screen.queryByRole("heading", { level: 3 })).toBeNull();
});

it("shows the new text when hz refuses the old one, and never sends the old one again", async () => {
  const newer = ask({ ask_id: "ask-blog-0002", digest: "b".repeat(64), why: "Now with the issues, too." });
  const { calls, set } = hz(heinzelJobs({ asks: [ask()] }), ({ digest }) => {
    if (digest === newer.digest) return set(heinzelJobs({ done: [allowed({ ask_id: newer.ask_id })] }));
    set(heinzelJobs({ asks: [newer] }));
    return { status: 409, body: { error: "This is not the text you saw" } };
  });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Allow" }));
  expect(await screen.findByText(/^This question has changed\./)).toBeVisible();
  expect(screen.getByText("Now with the issues, too.")).toBeVisible();
  const yes = screen.getByRole("button", { name: "Allow" });
  await waitFor(() => expect(yes).toBeEnabled(), { timeout: 3000 });
  await userEvent.click(yes);
  await screen.findByText("Saved: it may use this in its jobs.");
  const sent = await Promise.all(posted(calls, "/heinzel/answer-ask").map((call) => call.json()));
  expect(sent.map((body) => body.digest)).toEqual(["a".repeat(64), "b".repeat(64)]);
});

it("says so when the question was answered elsewhere, and hz's reason when a press does not count", async () => {
  let gone = false;
  const { set } = hz(heinzelJobs({ asks: [ask()] }), () => {
    if (gone) set(heinzelJobs());
    return { status: 400, body: { error: "Only a press on the card in the app is a yes" } };
  });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Allow" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Only a press on the card in the app is a yes.");
  gone = true;
  await waitFor(() => expect(screen.getByRole("button", { name: "Allow" })).toBeEnabled());
  await userEvent.click(screen.getByRole("button", { name: "Allow" }));
  expect(await screen.findByText("That question was already answered or taken back.")).toBeVisible();
});

it("takes back what it said of a press whose answer was lost, once what came of it is there", async () => {
  const { set } = hz(heinzelJobs({ asks: [ask()] }), () => {
    set(heinzelJobs()); // counted, and what came of it can be read a moment later
    throw new TypeError("Load failed");
  });
  const { client } = show();
  await userEvent.click(await screen.findByRole("button", { name: "Allow" }));
  expect(await screen.findByText("That question was already answered or taken back.")).toBeVisible();
  set(heinzelJobs({ done: [allowed()] }));
  await act(() => client.invalidateQueries());
  expect(await screen.findByText("Saved: it may use this in its jobs.")).toBeVisible();
  expect(screen.queryByText("That question was already answered or taken back.")).toBeNull();
});

function Chat() {
  const [refresh, next] = useState("m1");
  return (
    <>
      <button type="button" onClick={() => next("m2")}>
        Next answer
      </button>
      <JobAsks sessionId={pip} name="Pip" look={{}} refresh={refresh} />
    </>
  );
}

it("says a refusal only until the next answer of the chat", async () => {
  const { set } = hz(heinzelJobs({ asks: [ask()] }), () => {
    set(heinzelJobs());
    return { status: 400, body: { error: "Too late" } };
  });
  renderPage(<Chat />);
  await userEvent.click(await screen.findByRole("button", { name: "Allow" }));
  expect(await screen.findByText("That question was already answered or taken back.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Next answer" }));
  await waitFor(() => expect(screen.queryByText("That question was already answered or taken back.")).toBeNull());
});

const CHANGE = "Pip wants to change its job “Prepare my day”";
/** Pip read the calendar in this chat, so it asks before it changes its own job. */
const change = (more: Partial<HeinzelAsk> = {}) =>
  ask({
    ask_id: "ask-job",
    digest: "c".repeat(64),
    access: null,
    why: "",
    after_reading: true,
    was: morning(),
    job: morning({ task: "Look at my calendar.\nSay when I have to leave.", when: { ...morning().when, days: [] } }),
    ...more,
  });

it("shows what would be new about a job beside what stands today, and warns after private data", async () => {
  const says = "“Prepare my day”: runs every day at 07:00";
  const done = [cardDone({ ask_id: "ask-job", about: "job", says })];
  const { calls, set } = hz(heinzelJobs({ asks: [change()] }), () => set(heinzelJobs({ done })));
  show();
  const card = await screen.findByRole("region", { name: CHANGE });
  expect(card).toHaveTextContent("Is this what you want?");
  const part = (name: string) => within(card).getByRole("region", { name });
  expect(part("What it does")).toHaveTextContent("Look at my calendar. Say when I have to leave.");
  expect(part("What it does")).toHaveTextContent(`Until now: ${morning().task}`);
  expect(part("When")).toHaveTextContent("Every day at 07:00Until now: Weekdays at 07:00");
  expect(within(card).getAllByRole("region")).toHaveLength(2);
  expect(within(card).getByText("Everything else about it stays as it is.")).toBeVisible();
  await expectAccessible(card);
  await userEvent.click(within(card).getByRole("button", { name: "Change it" }));
  expect(await screen.findByText(`Saved: ${says}.`)).toBeVisible();
  const [press] = posted(calls, "/heinzel/answer-ask");
  expect(await press?.json()).toEqual({ session_id: pip, ask_id: "ask-job", digest: "c".repeat(64), yes: true });
});

const opus = { model: "opus", effort: "high" as const, access: "claude-code", title: "Opus 5.6", tier: null, why: "" };
const HAIKU = { model: "haiku", title: "Haiku 5.5", effort: null, effort_title: null };
const DEAR = "This job will cost clearly more than now. Opus 5.6 costs clearly more than Haiku 5.5 for the same work.";

it.each([
  ["what it costs", { now: HAIKU, costs_more: true, warning: DEAR, problem: null }, DEAR],
  ["which one does it now", { now: HAIKU, costs_more: false, warning: "", problem: null }, "Now it runs on Haiku 5.5."],
  ["that hz can't say", { status: 503, body: { error: "hz is away" } }, /hz can't say now whether this costs more/],
])("a card where only the model is another one names both, and says %s", async (_, answer, says) => {
  mockApi({
    "/api/heinzel/jobs": heinzelJobs({ asks: [change({ job: morning({ runs_on: opus }) })] }),
    "/api/heinzel/job-model": answer,
  });
  show();
  const card = await screen.findByRole("region", { name: CHANGE });
  const part = within(card).getByRole("region", { name: "What it runs on" });
  expect(part).toHaveTextContent("Opus 5.6 · HighUntil now: Auto");
  expect(within(card).getByText("hz is looking at what this costs.")).toBeVisible();
  expect(within(card).queryByRole("region", { name: "What it does" })).toBeNull();
  expect(await within(card).findByText(says)).toBeVisible();
  await expectAccessible(card);
});

it.each([
  ["once when it was chosen by name", { ...opus, model: "haiku", title: "Haiku 5.5", effort: null }, "Haiku 5.5", 0],
  [
    "when only the effort was chosen",
    { ...opus, model: null, title: "", effort: "low" as const, access: null },
    "Low",
    1,
  ],
])("a card names what does the job now %s", async (_, runs_on, before, more) => {
  mockApi({
    "/api/heinzel/jobs": heinzelJobs({
      asks: [change({ was: morning({ runs_on }), job: morning({ runs_on: opus }) })],
    }),
    "/api/heinzel/job-model": { now: HAIKU, costs_more: true, warning: DEAR, problem: null },
  });
  show();
  const card = await screen.findByRole("region", { name: CHANGE });
  expect(await within(card).findByText(DEAR)).toBeVisible();
  expect(within(card).getByText(`Chosen until now: ${before}`)).toBeVisible(); // it may run on another one by now
  expect(within(card).queryAllByText("Now it runs on Haiku 5.5.")).toHaveLength(more);
});

it("shows a new value beside the one that stands, for each needs a yes of its own", async () => {
  const fixed = (value: string) => ({ setup: { fixed: [{ name: "REHEARSAL", value }], ask_first: "" } });
  hz(heinzelJobs({ asks: [change({ was: morning(fixed("1")), job: morning(fixed("0")) })] }), () => heinzelJobs());
  show();
  const card = await screen.findByRole("region", { name: CHANGE });
  const part = within(card).getByRole("region", { name: "Fixed for each run" });
  expect(part).toHaveTextContent(/REHEARSAL=0\s*Until now: .*REHEARSAL=1/);
  expect(within(card).getAllByRole("region")).toHaveLength(1);
});

it.each([
  [["at"], "You did not say when. The time is my guess."],
  [["every_minutes", "from", "to"], "You did not say when. The time is my guess."],
  [["tell"], "You did not say how you hear of it. That is my guess."],
  [["days", "tell"], "You did not say when, nor how you hear of it. Both are my guess."],
  [[], null],
])("says what of a Heinzel, new or known, is only guessed: %j", async (guessed, words) => {
  hz(heinzelJobs({ asks: [suggest(kuno, { guessed }), change({ guessed })] }), () => null);
  show();
  for (const name of ["Kuno", CHANGE]) {
    const card = await screen.findByRole("region", { name });
    if (words) expect(within(card).getByText(words)).toBeVisible();
    else expect(within(card).queryByText(/my guess/)).toBeNull();
  }
});

it("names another level of a job, for the yes covers it too", async () => {
  hz(heinzelJobs({ asks: [change({ job: morning({ thinking: "thorough" }) })] }), () => heinzelJobs());
  show();
  const card = await screen.findByRole("region", { name: CHANGE });
  expect(within(card).getByRole("region", { name: "What it runs on" })).toHaveTextContent("ThoroughUntil now: Auto");
});

const wish = (day: Partial<NonNullable<HeinzelAsk["day"]>>) =>
  ask({ access: null, why: "", day: { usd: null, no_limit: false, go_on: false, ...day } });

const standing = (limit: Partial<HeinzelJobs["limit"]> = {}) => ({
  usd: 1,
  used_usd: 0.2,
  counted_usd: 0.2,
  until: null,
  went_on: 0,
  unpriced: false,
  ...limit,
});
const paused = { used_usd: 1.02, counted_usd: 1.02, until: "2026-03-05T00:00:00+01:00" };

it("raises the limit of a day only after a press, with what holds until then", async () => {
  const start = heinzelJobs({ asks: [wish({ usd: 5 })], limit: standing() });
  const done = [cardDone({ about: "day", says: "its jobs may use up to $5.00 a day" })];
  const { calls, set } = hz(start, () => set(heinzelJobs({ done })));
  show();
  const card = await screen.findByRole("region", { name: "Pip asks for another limit" });
  expect(card).toHaveTextContent("What its jobs may use in a day: Up to $5.00. Until now: Up to $1.00.");
  expect(card).toHaveTextContent("On a plan that is no bill, but your plan has less left.");
  await expectAccessible(card);
  await userEvent.click(within(card).getByRole("button", { name: "Allow" }));
  expect(await screen.findByText("Saved: its jobs may use up to $5.00 a day.")).toBeVisible();
  const [press] = posted(calls, "/heinzel/answer-ask");
  expect(await press?.json()).toMatchObject({ digest: "a".repeat(64), yes: true });
});

it.each<[string, Parameters<typeof wish>[0], Parameters<typeof standing>[0], string]>([
  ["more a day", { usd: 5 }, {}, "up to $4.80 more today: about $5.00 today in all"],
  ["more a day while paused", { usd: 5 }, paused, "up to $3.98 more today: about $5.00 today in all"],
  ["to go on", { go_on: true }, paused, "up to $1.00 more today: about $2.02 today in all"],
  ["both", { go_on: true, usd: 5 }, paused, "up to $5.00 more today: about $6.02 today in all"],
  ["more, after a press", { usd: 5 }, { used_usd: 1.9, counted_usd: 0.7 }, "up to $4.30 more today: about $6.20"],
  ["less than was used", { usd: 0.5 }, paused, "up to $0.00 more today: about $1.02 today in all"],
  ["no limit", { no_limit: true }, {}, "there is no limit, today included"],
  ["no limit, and to go on", { no_limit: true, go_on: true }, paused, "there is no limit, today included"],
])("adds up what one yes allows today: %s", async (_name, day, limit, allowed) => {
  hz(heinzelJobs({ asks: [wish(day)], limit: standing(limit) }), () => heinzelJobs());
  show();
  const card = await screen.findByRole("region", { name: /^Pip asks (for another limit|to go on today)$/ });
  expect(card).toHaveTextContent(allowed);
  expect(card.textContent?.match(/today (in all|included)/g)).toHaveLength(1);
  if (day.no_limit) expect(card).not.toHaveTextContent(/up to \$/);
});

it("names no amount for jobs that no limit can hold", async () => {
  hz(heinzelJobs({ asks: [wish({ usd: 5 })], limit: standing({ unpriced: true }) }), () => heinzelJobs());
  show();
  const card = await screen.findByRole("region", { name: "Pip asks for another limit" });
  expect(card).toHaveTextContent("hz can't tell what this costs");
  expect(card).not.toHaveTextContent(/more today/);
});

it("lets paused jobs go on today after a press", async () => {
  hz(heinzelJobs({ asks: [wish({ go_on: true })], limit: standing(paused) }), () => heinzelJobs());
  show();
  const card = await screen.findByRole("region", { name: "Pip asks to go on today" });
  expect(card).toHaveTextContent("Its jobs used about $1.02 today and are paused.");
  expect(within(card).getByRole("button", { name: "Go on today" })).toBeEnabled();
});

it("does not call jobs paused that are not, on a card of yesterday", async () => {
  const limit = standing({ used_usd: 0, counted_usd: 0 });
  hz(heinzelJobs({ asks: [wish({ go_on: true, usd: 5 })], limit }), () => heinzelJobs());
  show();
  const card = await screen.findByRole("region", { name: "Pip asks for another limit" });
  expect(card).not.toHaveTextContent("paused");
});

it("marks what is new and what fell out of a long task", async () => {
  const task = "Check my email and all my calendars, including the family calendar. Keep it brief.";
  const now = "Check my email and all my calendars. Leave out newsletters. Keep it brief.";
  hz(heinzelJobs({ asks: [change({ was: morning({ task }), job: morning({ task: now }) })] }), () => null);
  show();
  const part = await screen.findByRole("region", { name: "What it does" });
  const marked = (kind: string) => [...part.querySelectorAll(kind)].map((item) => item.textContent?.trim());
  expect(marked("ins")).toEqual(["calendars. Leave out newsletters."]);
  expect(marked("del")).toEqual(["calendars, including the family calendar."]);
});

it("does not say the old text once more where all of it stands in the new one", async () => {
  const more = morning({ task: `${morning().task} Leave out newsletters.` });
  hz(heinzelJobs({ asks: [change({ was: morning(), job: more })] }), () => null);
  show();
  const part = await screen.findByRole("region", { name: "What it does" });
  expect(part).toHaveTextContent("Only the marked words are new, all others stay.");
  expect(part).not.toHaveTextContent("Until now");
  expect([...part.querySelectorAll("ins")].map((item) => item.textContent)).toEqual(["Leave out newsletters."]);
});

it("shows the whole job when there is nothing to compare it with, with every character nobody would see", async () => {
  hz(heinzelJobs({ asks: [change({ was: null, job: morning({ title: "Day\u200b", today: true }) })] }), () => null);
  show();
  const card = await screen.findByRole("region", { name: "Pip wants to change its job “Day\\u{200b}”" });
  expect(
    within(card)
      .getAllByRole("heading", { level: 4 })
      .map((item) => item.textContent),
  ).toEqual(["What it does", "When", "Name", "Notification", "What it runs on", "Report"]);
  expect(card).not.toHaveTextContent(/Until now|stays as it is/);
});

it("shows what it would be there for beside what it is there for today, and says that a yes counts", async () => {
  const was_role = "Look after my blog.";
  const role = { words: "Look after my blog.\nAlways answer in German." };
  const asked = change({ job: null, was: null, role, was_role });
  const done = [cardDone({ ask_id: "ask-job", about: "role", says: "there for: Look after my blog" })];
  const { calls, set } = hz(heinzelJobs({ asks: [asked] }), () => set(heinzelJobs({ done })));
  show();
  const card = await screen.findByRole("region", { name: "Pip wants to change what it is there for" });
  expect(card).toHaveTextContent("Is this what you want?");
  expect(within(card).getByRole("region", { name: "What it is there for" })).toHaveTextContent(
    "Look after my blog. Always answer in German.Only the marked words are new, all others stay.",
  );
  await expectAccessible(card);
  await userEvent.click(within(card).getByRole("button", { name: "Change it" }));
  expect(await screen.findByText("Saved: there for: Look after my blog.")).toBeVisible();
  expect(posted(calls, "/heinzel/answer-ask")).toHaveLength(1);
});

it("puts a newer question about the same job in the older one's place, and lets its buttons rest", async () => {
  const newer = change({ ask_id: "ask-job-2", digest: "d".repeat(64), job: morning({ title: "My day" }) });
  const { set } = hz(heinzelJobs({ asks: [change()] }), () => {
    set(heinzelJobs({ asks: [newer] }));
    return { status: 409, body: { error: "This is not the text you saw" } };
  });
  show();
  await userEvent.click(await screen.findByRole("button", { name: "Change it" }));
  expect(await screen.findByText(/^This question has changed\./)).toBeVisible();
  expect(screen.getByRole("region", { name: "Name" })).toHaveTextContent("My dayUntil now: Prepare my day");
  expect(screen.getByRole("button", { name: "Change it" })).toBeDisabled();
});

it.each([
  ["access", ask({ why: "", after_reading: true }), "Pip asks for more access"],
  ["a new Heinzel", suggest(kuno, { after_reading: true }), "Kuno"],
])("warns beside a question about %s that was written after something was read", async (_, asked, name) => {
  hz(heinzelJobs({ asks: [asked] }), () => null);
  show();
  const card = await screen.findByRole("region", { name });
  expect(card).toHaveTextContent("It had read your data or something from outside before it wrote this");
  expect(card).not.toHaveTextContent("says why");
});

it.each([
  ["access", (heard: HeinzelAsk["heard"]) => ask({ why: "", after_reading: true, heard }), "Pip asks for more access"],
  ["a new Heinzel", (heard: HeinzelAsk["heard"]) => suggest(kuno, { after_reading: true, heard }), "Kuno"],
])(
  "names what was read before a question about %s, and warns of nothing where hz chose the words",
  async (_, asked, name) => {
    const { set } = hz(heinzelJobs({ asks: [asked(["mail", "files", "web"])] }), () => null);
    const { unmount } = show();
    expect(await screen.findByRole("region", { name })).toHaveTextContent(
      "It had read your mail, a file you gave it and pages on the web before it wrote this",
    );
    unmount();
    set(heinzelJobs({ asks: [asked([])] }));
    show();
    expect(await screen.findByRole("region", { name })).not.toHaveTextContent("before it wrote this");
  },
);

it.each([
  ["access", ["Pip asks for more access"]],
  ["jobs", ["Kuno", CHANGE]],
  [undefined, ["Pip asks for more access", "Kuno", CHANGE]],
] as const)("shows only the questions about %s where its page asks for these", async (about, names) => {
  hz(heinzelJobs({ asks: [ask(), suggest(kuno, { ask_id: "ask-kuno" }), change()] }), () => null);
  show({ about });
  const found = await screen.findAllByRole("heading", { level: 3 });
  expect(found.map((item) => item.textContent)).toEqual(names);
});

// `heinzelJobsAnswer.json` is what hz itself answers to `GET /api/heinzel/jobs`; a test of the core keeps it exact
// (tests/integration/heinzel_job_app_answer_test.py).
it("draws the exact answer of hz: a new Heinzel, a question about access, and the job", async () => {
  mockApi({ "/api/heinzel/jobs": answered });
  const first = show();
  expect(await screen.findByRole("region", { name: "Tick" })).toHaveTextContent(
    "Every hour, on the hour, day and night",
  );
  expect(facts(screen.getByRole("region", { name: "Let Pip use this in its jobs?" }))).toContain(
    "Reads your calendars",
  );
  first.unmount();
  renderPage(<Timetable sessionId={pip} name="Pip" jobs={answered as unknown as HeinzelJobs} retired={false} />);
  await userEvent.click(screen.getByRole("button", { name: "Look after the blog" }));
  expect(await screen.findByRole("textbox", { name: "What should Pip do?" })).toHaveValue(
    "Say whether the blog is well.",
  );
});

it("says one line for a question it can't show, and leaves everything around it", async () => {
  const quiet = vi.spyOn(console, "error").mockImplementation(() => undefined);
  const older = {
    ...suggest(kuno),
    ask_id: "ask-older",
    heinzel: { ...kuno, access: undefined, jobs: [{ may: [{}] }] },
  };
  const newer = { ...ask(), ask_id: "ask-newer", access: null, move: { workspace: "Studio" } };
  mockApi({ "/api/heinzel/jobs": { ...heinzelJobs(), asks: [older, newer, suggest(kuno, { ask_id: "ask-kuno" })] } });
  renderPage(
    <>
      <p>Everything else in the chat</p>
      <JobAsks sessionId={pip} name="Pip" look={{}} />
    </>,
  );
  expect(await screen.findByRole("button", { name: "Create Kuno" })).toBeVisible();
  const lines = screen.getAllByRole("alert").map((one) => one.textContent);
  expect(lines).toEqual(Array(2).fill(expect.stringMatching(/^Pip asks you something this app can't show\./)));
  expect(screen.getByText("Everything else in the chat")).toBeVisible();
  quiet.mockRestore();
});

it("stays one line when the whole answer has another shape", async () => {
  const quiet = vi.spyOn(console, "error").mockImplementation(() => undefined);
  mockApi({ "/api/heinzel/jobs": { session_id: pip, asks: [null] } });
  show();
  expect(await screen.findByRole("alert")).toHaveTextContent(/^Pip asks you something this app can't show\./);
  quiet.mockRestore();
});

it("asks to answer with another model, says today's, and one press allows it", async () => {
  const would = { model: "opus", title: "Opus", effort: "high", effort_title: "High" } as const;
  const today = { model: "sonnet", title: "Sonnet 5.6", effort: "medium", effort_title: "Medium" } as const;
  const talk = { would, today, line: "Strong and thorough." };
  const done = [cardDone({ about: "talk", says: "answers here with Opus" })];
  const { calls, set } = hz(heinzelJobs({ asks: [ask({ access: null, why: "", talk })] }), () =>
    set(heinzelJobs({ done })),
  );
  show();
  const card = await screen.findByRole("region", { name: "Answer you with Opus, High" });
  expect(card).toHaveTextContent("Today: Sonnet 5.6 · Medium");
  expect(card).toHaveTextContent("Strong and thorough.");
  await userEvent.click(within(card).getByRole("button", { name: "Allow" }));
  expect(await screen.findByText("Saved: answers here with Opus.")).toBeVisible();
  expect(posted(calls, "/heinzel/answer-ask")).toHaveLength(1);
});

it("leaves out what the model is good for when only the effort would change", async () => {
  const today = { model: "haiku", title: "Haiku 5.5", effort: "low", effort_title: "Low" } as const;
  const talk = { would: { ...today, effort: "max", effort_title: "Max" } as const, today, line: "The fastest." };
  hz(heinzelJobs({ asks: [ask({ access: null, why: "", talk })] }), () => heinzelJobs());
  show();
  const card = await screen.findByRole("region", { name: "Answer you with Haiku 5.5, Max" });
  expect(card).toHaveTextContent("Today: Haiku 5.5 · Low");
  expect(card).not.toHaveTextContent("The fastest.");
});

const woken = cardDone({ about: "wake", says: "wakes itself: looks for the parcel" });
const WOKEN = "Saved: wakes itself: looks for the parcel.";

it("shows a time at which it wants to wake itself with all its words, and one press keeps it", async () => {
  const wake = {
    entry_id: "own-1",
    line: "Looks for the parcel, every hour until 18:00 today",
    prompt: "Look whether the parcel came.",
    tell: "needs-you",
    today: null,
    runs_on: "Haiku 4.5, low",
    why_model: "It only looks.",
  } as const;
  const { calls, set } = hz(heinzelJobs({ asks: [ask({ access: null, why: "", wake })] }), () =>
    set(heinzelJobs({ done: [woken] })),
  );
  show();
  const card = await screen.findByRole("region", { name: "Pip wants to wake itself" });
  expect(card).toHaveTextContent("Looks for the parcel, every hour until 18:00 today");
  expect(card).toHaveTextContent("Look whether the parcel came.");
  expect(card).toHaveTextContent("What it runs on:Haiku 4.5, low: It only looks.");
  await userEvent.click(within(card).getByRole("button", { name: "Allow" }));
  expect(await screen.findByText(WOKEN)).toBeVisible();
  expect(posted(calls, "/heinzel/answer-ask")).toHaveLength(1);
});

it("says no more that a yes was done once the chat went on", async () => {
  const wake = { entry_id: "own-1", line: "Looks for the parcel", prompt: "Look.", tell: "needs-you", today: null };
  const { set } = hz(heinzelJobs({ asks: [ask({ access: null, why: "", wake } as Partial<HeinzelAsk>)] }), () =>
    set(heinzelJobs({ done: [woken] })),
  );
  const at = (refresh: string) => <JobAsks sessionId={pip} name="Pip" look={{}} refresh={refresh} />;
  sessionStorage.setItem("hz.token", "test-token");
  const client = queryClient();
  const view = render(<Providers client={client}>{at("1")}</Providers>);
  await userEvent.click(await screen.findByRole("button", { name: "Allow" }));
  expect(await screen.findByText(WOKEN)).toBeVisible();
  view.rerender(<Providers client={client}>{at("2")}</Providers>);
  await waitFor(() => expect(screen.queryByText(WOKEN)).not.toBeInTheDocument());
});

it("shows what is new about it beside what stands today", async () => {
  const today = {
    line: "Looks for the parcel, every hour",
    prompt: "Look for it.",
    tell: "needs-you",
    runs_on: "",
    why_model: "",
  } as const;
  const wake = { ...today, entry_id: "own-1", prompt: "Ask Ada for it.", today };
  hz(heinzelJobs({ asks: [ask({ access: null, why: "", wake })] }), () => heinzelJobs());
  show();
  const card = await screen.findByRole("region", { name: "Pip wants to change when or why it wakes itself" });
  expect(card).toHaveTextContent("Ask Ada for it.");
  expect(card).toHaveTextContent(/Until now: .*for it/);
  expect(card).toHaveTextContent("Looks for the parcel, every hour");
  expect(within(card).getByRole("button", { name: "Change it" })).toBeVisible();
});
