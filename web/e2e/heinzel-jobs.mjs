// A Heinzel is made in the chat with one press, and a job is a text box and a time on its page (ADR 0194), in the three
// cases it is made for: a private life, a team at work, and a watch over a project. The real page with local API fakes,
// in Chromium and WebKit on a phone (with taps) and a desk, light and dark, with axe on every state. HZ_JOBS_PICTURES: a
// folder for pictures; HZ_JOBS_ONLY: one engine and width, such as `chromium-390`; HZ_JOBS_WALK: one walk, such as
// `created`. Where it stands goes to stderr, with the seconds since the start: a walk that is cut off says so itself.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { builtPage } from "./built-page.mjs";
import { pageRests } from "./page-rests.mjs";
import { scaled } from "./timing.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const pictures = process.env.HZ_JOBS_PICTURES;
const only = process.env.HZ_JOBS_ONLY;
const walked = process.env.HZ_JOBS_WALK;
if (pictures) mkdirSync(pictures, { recursive: true });
const began = Date.now();
const note = (step) => console.error(`${((Date.now() - began) / 1000).toFixed(1).padStart(6)} s  ${step}`);
const pip = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const digest = (letter) => letter.repeat(64);

const read = (...kinds) => ({ may: kinds.map((data) => ({ kind: "read", data })) });
const inFolder = (rehearsal = false) => ({ may: [{ kind: "folder", folder: "/Users/ada/blog", rehearsal }] });
const blog = {
  job_id: "job-blog",
  title: "Look after the blog",
  task: "Look whether the blog is well: the page answers, no link is dead, and the last text went out. Only look, and tell me what is wrong.",
  when: { times: ["00:25", "07:25"], days: [], every_minutes: null, first: null, last: null },
  tell: "needs-you",
  with_sound: false,
  today: false,
  thinking: null,
  runs_on: null,
  skill: "",
};
const talks = {
  job_id: "job-talks",
  title: "Get my one-to-ones ready",
  task: "Look at what changed in the issues since last week and at my calendar. For each one-to-one of this week, write me what went well, what is stuck and one question to ask.",
  when: { times: ["08:00"], days: ["mon"], every_minutes: null, first: null, last: null },
  tell: "every-time",
  with_sound: false,
  today: false,
  thinking: null,
  runs_on: null,
};
const meals = {
  job_id: "job-meals",
  title: "Plan the meals",
  task: "Look at my calendar for the evenings of the week. Write a meal for each one, quick where I come home late, and a list of what to buy.",
  when: { times: ["18:00"], days: ["sun"], every_minutes: null, first: null, last: null },
  tell: "every-time",
  with_sound: false,
  today: false,
  thinking: null,
  runs_on: null,
};
const asked = (letter, rest = {}) => ({
  ask_id: `ask-${letter}`,
  session_id: pip,
  by: "heinzel",
  why: "",
  access: null,
  heinzel: null,
  digest: digest(letter),
  asked_at: "2026-03-04T19:00:00Z",
  state: "open",
  has: read(),
  job: null,
  day: null,
  was: null,
  role: null,
  was_role: "",
  other: null,
  look: null,
  touches: [],
  after_reading: false,
  problem: null,
  ...rest,
});
const EFFORTS = { low: "Low", medium: "Medium", high: "High", xhigh: "Extra high", max: "Max" };
const runsOn = (model, title, effort = null) => ({ model, title, effort, effort_title: effort && EFFORTS[effort] });
const offered = (model, title, line, efforts = Object.keys(EFFORTS)) => ({
  model,
  title,
  line,
  efforts: efforts.map((effort) => ({ effort, title: EFFORTS[effort] })),
  usual_effort: "medium",
  usable: true,
  why_not: "",
});
/** What a job runs on: Opus is the dear one here. */
function jobModel(query) {
  const dear = query.get("thinking") === "thorough" || query.get("model") === "opus";
  const now = runsOn("haiku", "Haiku 5.5");
  return {
    models: [
      offered("opus", "Opus 5.6", "For hard work that needs care."),
      offered("sonnet", "Sonnet 5.6", "For everyday work: a good answer in good time."),
      offered("haiku", "Haiku 5.5", "Fast, and costs the least. Good for short questions and reminders.", [
        "low",
        "medium",
        "high",
      ]),
    ],
    simple: [
      { thinking: null, runs_on: now },
      { thinking: "quick", runs_on: runsOn("haiku", "Haiku 5.5", "low") },
      { thinking: "normal", runs_on: runsOn("sonnet", "Sonnet 5.6", "medium") },
      { thinking: "thorough", runs_on: runsOn("opus", "Opus 5.6", "high") },
    ],
    now,
    would: dear ? runsOn("opus", "Opus 5.6", "high") : now,
    costs_more: dear,
    warning: dear ? DEAR : "",
    instead: "",
    problem: null,
  };
}
const DEAR =
  "This job will cost clearly more than now. Opus 5.6 costs about 5 times as much as Haiku 5.5 for the same work.";
/** What a press for a finger is looked at in, when a state is looked at as a whole. */
const PARTS = /^(What Pip does by itself|What Pip may use|Changes|Waiting for|Pip asks)/;
const at = (hours) => new Date(Date.now() + hours * 3_600_000).toISOString();
/** The next full hour of `every` hours, counted from 06:00 UTC, which is 07:00 in Berlin in winter. */
const nextFull = (every, more = 0, from = 6) => {
  const [step, shift] = [every * 3_600_000, from * 3_600_000];
  return new Date((Math.floor((Date.now() - shift) / step) + 1) * step + shift + more * 3_600_000).toISOString();
};
const WATCHED =
  "## One thing needs you\n\nThe page answers. I could **not find out** whether links are dead: the program that looks is not there.\n\n- Look at `links`.";
const DAY =
  "## Two meetings, and an hour for yourself\n\nThe dentist is at 11:00, and the call with your sister at 17:30. Nothing meets.\n\n- **Prepare**: the insurance card.\n- **Buy**: plums, for the cake you want to bring on Friday.\n- **Do not forget**: the parcel at the neighbour's.";
const run = (id, rest = {}) => ({
  run_id: id,
  job_id: blog.job_id,
  meant_for: at(-3),
  started_at: at(-3),
  seconds: 38,
  outcome: "done",
  reason: "",
  report: WATCHED,
  ...rest,
});

/** What a Heinzel or one of its jobs used this month, all of it covered by the plan. */
const spent = (key, name, cost_usd, runs) => ({ key, name, cost_usd, covered_usd: cost_usd, runs, unpriced: 0 });
/** What a Heinzel changed about its job in one answer, as the list says it. */
const changed = (id, rest = {}) => ({
  change_id: `change-${id}`,
  at: at(-1),
  by: "heinzel",
  asked: false,
  after_reading: false,
  why: "You want to read it before the train leaves.",
  turn_id: "t1",
  kind: "changed",
  job_id: blog.job_id,
  title: blog.title,
  line: `“${blog.title}”: runs every day at 06:30`,
  parts: [{ what: "when", was: "every day at 00:25 and 07:25", now: "every day at 06:30" }],
  undoes: [],
  undone: false,
  undo: { also: [], result: [{ what: "when", was: "every day at 06:30", now: "every day at 07:00" }] },
  no_undo: "",
  ...rest,
});

const often = ({ every_minutes: every, first, last }) =>
  `${every === 60 ? "every hour" : `every ${every / 60} hours`}${first ? ` from ${first} to ${last}` : ""}`;
/** What a yes to a card about other times saves: made from that very question, so a wrong one is seen after the press. */
const savedFrom = ({ was, other }) => {
  const [before, after] = [often(was.when), often(other.job.when)];
  return {
    job_id: other.job.job_id,
    title: other.job.title,
    line: `“${other.job.title}”: runs ${after}`,
    parts: [{ what: "when", was: before, now: after }],
    undo: { also: [], result: [{ what: "when", was: after, now: before }] },
  };
};

/** What hz keeps of an answered card, under the answer that asked. */
const cameOf = (ask, more) => ({
  ...{ ask_id: ask.ask_id, kind: "card", turn_id: "t1", at: at(0), yes: true, about: "job", session_id: pip },
  ...{ name: "Pip", look: null, did: "changed", says: "", stands: "so", changes: [], ...more },
});

const NOT_YET = "hz can't do this yet; you can say no, or leave the question open";

/** hz as the page sees it: one Heinzel, its jobs, and what a press does. */
function workspace({
  jobs = [],
  asks = [],
  access = read(),
  role = "",
  service = true,
  refuse = null,
  messages = [],
  files = [],
  ai = "claude-code",
  widgets = [],
  own = [],
} = {}) {
  const none = () => ({ session_id: pip, items: [], next_cursor: null });
  const limit = { usd: 1, used_usd: 0.12, counted_usd: 0.12, until: null, went_on: 0, unpriced: false };
  const runs = jobs.length ? [run("run-1")] : [];
  const now = { limit, jobs, asks, access, role, service, runs, saved: [], changes: [], done: [] };
  const problem =
    ai === "claude-code" ? null : "Heinzels can't work through Codex yet. Choose another AI in Settings, AI.";
  const presses = [];
  const state = () => ({
    session_id: pip,
    role: now.role,
    jobs: now.jobs,
    access: now.access,
    asks: now.asks,
    done: now.done,
    problem,
    limit: now.limit,
    service: now.service,
    zone: "Europe/Berlin",
    home: "/Users/ada",
    readable: ["work-items", "calendar"],
    folders: true,
    sources: [
      { data: "work-items", provider: "github", others: [], problem: "" },
      { data: "mail", provider: "larch-mail", others: [], problem: "" },
      { data: "calendar", provider: "larch-days", others: [], problem: "" },
    ],
  });
  const session = () => ({
    session_id: pip,
    heinzel_id: pip,
    kind: "heinzel",
    name: "Pip",
    appearance: { age: "grown", build: "regular", accessories: ["scarf"], hat: "teal" },
    profile_revision: 1,
    contract_version: null,
    state: "awake",
    last_seq: 1,
    messages,
    pending_actions: [],
    questions: [],
    contracts: [],
    attachments: [],
    costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2, unknown_turns: 0 },
    schedule: null,
    has_more: false,
  });
  const answers = {
    "/api/heinzel/session": session,
    "/api/heinzel/new-chat": session,
    "/api/system/runner/chat/heinzel-actions": () => [],
    "/api/heinzel/sessions": () => ({
      sessions: [
        {
          session_id: pip,
          name: "Pip",
          appearance: { age: "grown", build: "regular", accessories: ["scarf"], hat: "teal" },
          state: "awake",
          last_seq: 1,
          updated_at: at(-1),
          waiting_count: now.asks.length,
          runs_last_hour: 0,
          queued_runs: 0,
          last_run_failed: false,
          last_approved_at: null,
          activity: now.asks.length ? "waiting_for_you" : "idle",
        },
      ],
    }),
    "/api/heinzel/level": () => ({
      session_id: pip,
      profile_revision: 1,
      level: "auto",
      provider: null,
      model: null,
      problem,
      runs_as: null,
    }),
    "/api/ai/access/list": () => ({
      selected: ai,
      options: [
        { name: "claude-code", title: "Claude Code", core_engine: false, plugin: null, models: [] },
        { name: "codex", title: "Codex", core_engine: false, plugin: null, models: [], heinzels: false },
      ],
    }),
    "/api/org/calendars": () => ({ provider: "larch-days", read: ["Ada", "Family"], switched_off: [], problem: null }),
    "/api/ai/models": () => ({ access: "claude-code", title: "Claude Code", billing: "plan", models: [], efforts: [] }),
    "/api/ai/usage": () => ({
      breakdowns: {
        heinzel: jobs.length ? [spent(pip, "Pip", 0.9, 21)] : [],
        job: jobs.map(({ job }, place) => spent(`${pip}/${job.job_id}`, job.title, place ? 0.004 : 0.86, 20 - place)),
      },
    }),
    "/api/heinzel/data-rights": () => ({
      session_id: pip,
      ai: "Claude Code",
      allowed: [],
      questions: [],
      missed: [],
      kept_in: null,
    }),
    "/api/heinzel/latest-scheduled-agent-proposal": () => null,
    "/api/heinzel/latest-profile-proposal": () => null,
    // The older records: nothing in them, but for one file where a walk looks into the fold.
    "/api/heinzel/personal-artifacts": () => ({ session_id: pip, artifacts: files }),
    "/api/heinzel/notification-proposals": none,
    "/api/heinzel/skill-drafts": none,
    "/api/heinzel/agent-schedules": none,
    "/api/heinzel/connected-read-options": () => [],
    "/api/heinzel/connected-read-state": () => ({ session_id: pip, status: "none", proposal: null }),
    "/api/heinzel/connected-read-set-proposal": () => null,
    "/api/heinzel/latest-source-suggestion-view": () => null,
    "/api/heinzel/latest-source-set-suggestion-view": () => null,
    "/api/heinzel/latest-schedule-suggestion-view": () => null,
    "/api/heinzel/release-draft-activity": () => [],
    "/api/system/daemon/status": () => ({ installed: service, platform: "darwin", paused: false }),
    "/api/system/config/show": () => ({ settings: [] }),
    "/api/system/notify/push": () => ({ feature: true, on: false, kinds: {}, devices: [], detail: "", share: false }),
    "/api/system/ui/widgets": (_, query) => widgets.filter(({ id }) => id === (query.get("item") ?? id)),
    "/api/heinzel/jobs": (_, query) => (query.get("session_id") === born ? now.born : state()),
    "/api/heinzel/set-role": ({ role: said }) => {
      now.role = said;
      return state();
    },
    "/api/heinzel/save-job": ({ session_id, at = [], days = [], every_minutes = null, first, last, saw, ...rest }) => {
      const { of_month: [month] = ["none"], not_after: latest, model, effort, ...job } = rest;
      assert.equal(
        saw,
        now.jobs.find((one) => one.job.job_id === job.job_id)?.saved ?? 0,
        "it says what it writes over",
      );
      const was = now.jobs.find((one) => one.job.job_id === job.job_id)?.job.runs_on ?? null;
      const kept = {
        ...job,
        // Without a word of it, what somebody chose stays.
        runs_on:
          model === undefined ? was : model || effort ? { model, effort, access: null, title: "Opus 5.6" } : null,
        job_id: job.job_id || `job-${now.jobs.length + 1}`,
        title: job.title.trim() || job.task.slice(0, 60),
        when: {
          times: at,
          days,
          every_minutes,
          first: first || null,
          last: last || null,
          ...(month !== "none" && { of_month: [month] }),
          ...(latest && { not_after: latest }),
        },
      };
      now.saved.push(kept);
      const view = { job: kept, saved: now.saved.length, state: "on", next_run: nextFull(24), last_run: null };
      now.jobs = now.jobs.some((one) => one.job.job_id === kept.job_id)
        ? now.jobs.map((one) => (one.job.job_id === kept.job_id ? { ...one, ...view, last_run: one.last_run } : one))
        : [...now.jobs, view];
      return state();
    },
    "/api/heinzel/ask-access": ({ access: wanted }) => {
      const ask = asked("c", { by: "person", access: wanted, has: now.access });
      now.asks = [...now.asks.filter((open) => !open.access), ask];
      return ask;
    },
    "/api/heinzel/take-access": () => {
      now.access = read();
      return state();
    },
    "/api/heinzel/answer-ask": (press) => {
      presses.push(press);
      const ask = now.asks.find((open) => open.ask_id === press.ask_id);
      if (press.yes && ask.heinzel?.name === "Mo") return { status: 400, error: NOT_YET };
      if (refuse && press.digest === refuse.old) {
        now.asks = [refuse.next];
        return { status: 409, error: "This is not the text you saw; look at the question again before you answer" };
      }
      assert.equal(press.digest, ask.digest, "the press names the text that was shown");
      now.asks = now.asks.filter((open) => open !== ask);
      const keep = (more) => {
        now.done = [...now.done, cameOf(ask, more)];
      };
      if (!press.yes) keep({ yes: false, did: "nothing" });
      else if (ask.job) keep({ says: `“${ask.job.title}”: another task` });
      else if (ask.access) keep({ about: "access", says: "it may use this in its jobs" });
      if (press.yes && ask.day) {
        keep({ about: "day", says: `its jobs may use up to $${ask.day.usd.toFixed(2)} a day` });
        now.limit = { ...now.limit, usd: ask.day.usd, until: null };
        return state();
      }
      if (press.yes && ask.heinzel) {
        const [job] = ask.heinzel.jobs;
        const first = { ...run("run-first"), job_id: job.job_id, outcome: "running", seconds: null, report: "" };
        const next_run = nextFull(job.when.every_minutes ? 1 : 24);
        now.born = {
          ...state(),
          session_id: born,
          access: ask.heinzel.access,
          jobs: [{ job, state: "on", next_run, last_run: first }],
        };
        keep({ about: "heinzel", session_id: born, name: ask.heinzel.name, look: ask.look, did: "made" });
        return { ...state(), created: born };
      }
      if (press.yes && ask.other) {
        const { session_id, name, state: wanted } = ask.other;
        const retired = wanted === "retire";
        const mine = { by: "person", asked: true, why: "", turn_id: null };
        if (!retired) now.changes = [changed("7", { ...mine, ...savedFrom(ask) })];
        const did = retired ? { did: "retired" } : { says: now.changes[0].line, changes: now.changes };
        keep({ about: "other", session_id, name, look: ask.look, ...did });
        return { ...state(), changed: { session_id, name, changes: retired ? [] : ["change-7"], retired } };
      }
      if (press.yes) now.access = ask.access;
      return state();
    },
    "/api/heinzel/run-job-now": ({ job_id }) => {
      const begun = run("run-now", {
        job_id,
        meant_for: null,
        started_at: at(0),
        outcome: "running",
        seconds: null,
        report: "",
      });
      now.runs = [begun, ...now.runs];
      const view = now.jobs.find((one) => one.job.job_id === job_id);
      view.last_run = begun;
      return begun;
    },
    "/api/heinzel/limit-jobs": ({ usd }) => {
      const most = usd === "none" ? null : Number(usd);
      now.limit = { ...now.limit, usd: most, until: most !== null && now.limit.counted_usd >= most ? at(9) : null };
      return state();
    },
    "/api/heinzel/go-on": () => {
      now.limit = { ...now.limit, counted_usd: 0, until: null, went_on: now.limit.went_on + 1 };
      return state();
    },
    "/api/heinzel/pause-job": () => {
      now.jobs = now.jobs.map((view) => ({ ...view, state: "paused", next_run: null }));
      return state();
    },
    "/api/heinzel/resume-job": () => {
      now.jobs = now.jobs.map((view) => ({ ...view, state: "on", next_run: at(5) }));
      return state();
    },
    "/api/heinzel/restore": ({ session_id }) => {
      now.done = now.done.map((one) => (one.session_id === session_id ? { ...one, stands: "undone" } : one));
      const { name = "Pip", look = null } = now.done.find((one) => one.session_id === session_id) ?? {};
      return { ...session(), session_id, name, ...(look && { appearance: look }) };
    },
    "/api/heinzel/own-schedule": (_, query) => ({
      session_id: query.get("session_id"),
      entries: own,
      today: 0,
      a_day: 48,
    }),
    "/api/heinzel/changes": (_, query) => ({ session_id: query.get("session_id"), changes: now.changes, more: false }),
    // The press names every change that goes with it; that one and those are undone, and the Undo is a change itself.
    "/api/heinzel/undo-change": ({ session_id, change_id, also, newest }) => {
      assert.equal(newest, now.changes[0].change_id, "and up to where the list went");
      const wanted = now.changes.find((one) => one.change_id === change_id);
      assert.deepEqual(
        also,
        wanted.undo.also.map((one) => one.change_id),
        "the press names what was shown",
      );
      const [back] = wanted.undo.result;
      now.changes = [
        changed(`${change_id}0`, {
          by: "person",
          why: "",
          turn_id: null,
          line: `“${wanted.title}”: runs ${back.now}`,
          parts: [back],
          undoes: [change_id, ...also],
        }),
        ...now.changes.map((one) =>
          [change_id, ...also].includes(one.change_id) ? { ...one, undone: true, undo: null } : one,
        ),
      ];
      now.done = now.done.map((one) =>
        one.changes.some((each) => each.change_id === change_id)
          ? { ...one, stands: "undone", says: `“${wanted.title}”: runs ${back.now}` }
          : one,
      );
      return { session_id, changes: now.changes, more: false };
    },
    "/api/heinzel/remove-job": () => {
      now.jobs = [];
      return state();
    },
    "/api/heinzel/job-runs": () => now.runs,
    "/api/heinzel/job-model": (_, query) => jobModel(query),
    "/api/heinzel/job-run": (_, query) => now.runs.find((one) => one.run_id === query.get("run_id")),
  };
  /** The run that was tried is over: the next read finds its report. */
  const finish = () => {
    const over = { ...run("run-now"), meant_for: null, report: DAY };
    now.runs = now.runs.map((one) => (one.outcome === "running" ? { ...over, job_id: one.job_id } : one));
    now.jobs = now.jobs.map((view) => ({ ...view, last_run: now.runs[0] }));
  };
  return { answers, presses, finish, now };
}

/** "Anton only every two hours", "Anton is not needed any more", said to Pip: a card each, one press, and a way back. */
async function other(options) {
  const [job] = kuno.jobs;
  const slower = { ...job, when: { ...job.when, every_minutes: 120, first: "08:00", last: "22:00" } };
  const about = { session_id: born, name: "Anton", job: null, job_id: null, several: false, state: null };
  const more = { look: kuno.appearance, touches: [job] };
  const old = "hz-01ARZ3NDEKTSV4RRFFQ69G5FBE";
  const berta = { age: "grown", beard: "none", hat: "green", shirt: "rose", build: "slim", accessories: ["scarf"] };
  const hz = workspace({
    asks: [
      asked("d", { ...more, other: { ...about, job: slower, job_id: job.job_id }, was: job }),
      asked("e", { ...more, look: berta, other: { ...about, name: "Berta", session_id: old, state: "retire" } }),
    ],
  });
  const { page, context, press, sound, errors } = await opened(options.browser, {
    ...options,
    view: "today",
    name: "other",
    hz,
  });
  const card = page.getByRole("region", { name: "Anton: every 2 hours from 08:00 to 22:00" });
  await card.getByText("Until now: every hour, on the hour, day and night.").waitFor();
  await sound("asks", card);
  await sound("retires", page.getByRole("region", { name: "Retire Berta?" }));
  await press(card.getByRole("button", { name: "Change Anton" }));
  // What was saved are the times that the pressed card named.
  const done = page.getByRole("region", { name: "Anton", exact: true });
  await done.getByRole("button", { name: /^Undo/ }).waitFor();
  await done.getByText("runs every 2 hours from 08:00 to 22:00.", { exact: false }).waitFor();
  /** Undo and the way to the other one: one row, from the same left edge as the words above. */
  const oneRow = async (part, name) => {
    const boxes = [
      part.getByRole("heading").locator(".."),
      part.getByRole("button", { name: /^Undo/ }),
      part.getByRole("button", { name }),
    ].map((one) => one.boundingBox());
    const [head, back, open] = await Promise.all(boxes);
    assert.ok(Math.abs(back.x - head.x) < 1, `Undo begins at ${back.x}, the card's words at ${head.x}`);
    assert.ok(Math.abs(back.y - open.y) < 1 && open.x > back.x, `${name} stands beside Undo`);
    assert.ok(Math.abs(back.height - open.height) < 1, `both are as tall: ${back.height} and ${open.height}`);
  };
  await oneRow(done, "Open Anton");
  await sound("changed");
  // A card that has just moved up takes no press for a moment (`useSteadyCards`), and a person reads it first.
  await page.waitForTimeout(1_000);
  await press(page.getByRole("button", { name: "Retire Berta" }));
  const retired = page.getByRole("region", { name: "Berta is retired" });
  await retired.waitFor();
  await oneRow(retired, "Open Berta");
  await sound("retired");
  await press(retired.getByRole("button", { name: "Undo", exact: true }));
  const back = page.getByRole("region", { name: "Berta is back" });
  await back.getByText("Its jobs stay paused until you start them.").waitFor();
  await sound("back", back);
  assert.deepEqual(errors, []);
  await context.close();
}

/** What a finger presses: buttons and lists. */
const pressed = (part) => part.getByRole("button").or(part.locator("select"));

async function opened(browser, { width, mode, engine, view, name = view, hz }) {
  const phone = width < 700;
  const where = `${engine} ${width} ${mode} ${name}`;
  note(`${where}: opens`);
  const context = await browser.newContext({
    viewport: { width, height: phone ? 844 : 900 },
    timezoneId: "America/New_York", // the person reads elsewhere: the job's times stay the workspace's
    ...(phone ? { hasTouch: true, isMobile: true } : {}),
  });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  page.on("dialog", (dialog) => errors.push(`a dialog opened: ${dialog.message()}`));
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      const answer = hz.answers[url.pathname];
      const body = await answer?.(request.postDataJSON(), url.searchParams);
      if (body?.events) await route.fulfill({ contentType: "text/event-stream", body: body.events });
      else if (body === undefined)
        await route.fulfill({ status: 404, json: { error: `no answer for ${url.pathname}` } });
      else await route.fulfill({ status: Number.isInteger(body?.status) ? body.status : 200, json: body });
    },
  );
  await page.goto(`${base}/e2e/heinzel-jobs.html?mode=${mode}&view=${view}&heinzel=${pip}`);
  await pageRests(page);
  note(`${where}: stands`);
  const press = (target) => (phone ? target.tap() : target.click());
  let shot = 0;
  /** Every state is checked as it stands: names, contrast, nothing wider than the screen, targets for a finger. */
  const sound = async (state, part) => {
    const target = part ?? page.locator("body");
    note(`${where}: ${state}`);
    await target.scrollIntoViewIfNeeded();
    // What turns while something runs never ends, so only what does end is waited for.
    // Asked again and again, within the limit of every wait: the promise of one that stands still never answers.
    const ends = await page.evaluateHandle(() =>
      document.getAnimations().filter((one) => one.effect?.getComputedTiming().endTime !== Number.POSITIVE_INFINITY),
    );
    await page.waitForFunction(
      (all) => all.every((one) => !one.pending && ["finished", "idle"].includes(one.playState)),
      ends,
    );
    await ends.dispose();
    shot += 1;
    if (pictures) {
      const file = `${String(shot).padStart(2, "0")}-${name}-${state}-${engine}-${width}-${mode}.png`;
      await page.screenshot({ path: `${pictures}/${file}`, fullPage: !(await page.locator("dialog[open]").count()) });
    }
    await page.evaluate(axe);
    const violations = await target.evaluate(async (node) => {
      const found = await window.axe.run(node, {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
      });
      return found.violations.map((item) => `${item.id}: ${item.nodes.map((n) => n.target.join(" ")).join("; ")}`);
    });
    assert.deepEqual(violations, [], `axe on ${state} in ${mode} at ${width}`);
    const wide = await page.evaluate(
      () =>
        [...document.querySelectorAll("body *")]
          .filter((one) => one.getBoundingClientRect().right > innerWidth + 0.5)
          // A card's other view waits beside the one that shows, clipped and inert.
          .filter((one) => !one.closest(".sr-only, [data-view][inert]")).length,
    );
    assert.equal(wide, 0, `${state} fits the screen at ${width}`);
    if (phone)
      // Of the whole page only the parts this journey is about: the older sections have checks of their own.
      for (const button of await pressed(part ?? page.getByRole("region", { name: PARTS })).all())
        if (await button.isVisible()) {
          const box = await button.boundingBox();
          assert.ok(box.height >= 43.5, `${await button.textContent()} is large enough for a finger in ${state}`);
        }
  };
  return { page, context, press, sound, errors, phone };
}

const table = (page) => page.getByRole("region", { name: "What Pip does by itself" });
/** One thing it does by itself; `open` shows all of it. */
const rowOf = (page, title) =>
  table(page)
    .getByRole("listitem")
    .filter({ has: page.getByRole("switch", { name: title }) });
const openRow = (press, row, title) => press(row.getByRole("button", { name: new RegExp(`^${title}`) }));

/** The name of the AI and of the calendars come from questions of their own, so the last words may come a moment later. */
async function says(card, parts) {
  let text = await card.textContent();
  for (let left = 40; left > 0 && !parts.every((part) => text.includes(part)); left--) {
    await card.page().waitForTimeout(50);
    text = await card.textContent();
  }
  for (const part of parts) assert.ok(text.includes(part), `the card says: ${part}`);
  return text;
}

/** hz has it: the last job it was given holds this. */
async function saved(page, hz, wanted) {
  await table(page).getByText("Saved", { exact: true }).waitFor();
  const [key, value] = Object.entries(wanted)[0];
  const until = Date.now() + scaled(10_000);
  while (JSON.stringify(hz.now.saved.at(-1)?.[key]) !== JSON.stringify(value)) {
    assert.ok(Date.now() < until, `hz has ${key}: ${JSON.stringify(hz.now.saved.at(-1))}`);
    await page.waitForTimeout(50);
  }
}

/** A private life: from nothing to a prepared day, with a text box, a time and one press for the calendar. */
async function day(options) {
  const hz = workspace();
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "day", hz });
  await page.getByText("Nothing yet. Pip only answers when you write.").waitFor();
  assert.equal(await page.getByRole("region", { name: "Older records" }).count(), 0, "nothing old, no fold");
  await sound("empty");
  await press(page.getByRole("button", { name: "Add one" }));
  const form = page.getByRole("form", { name: "Something new" });
  await press(form.getByRole("button", { name: "Switch it on" }));
  await form.getByText("Say what it should do.").waitFor();
  const task = form.getByRole("textbox", { name: "What should Pip do?" });
  await task.fill("Look at my calendar. Tell me what today brings, and remind me of one thing I would forget.");
  await form.getByRole("combobox", { name: "When" }).selectOption("weekdays");
  await press(form.getByText("Short name, latest start, and what it runs on"));
  await form.getByRole("textbox", { name: "Short name" }).fill("Prepare my day");
  await sound("new", form);
  await press(form.getByRole("button", { name: "Switch it on" }));
  await form.waitFor({ state: "detached" });
  const card = rowOf(page, "Prepare my day");
  await card.getByText("Weekdays", { exact: false }).first().waitFor();
  await press(page.getByRole("button", { name: "Say what Pip helps with" }));
  await page.getByRole("textbox", { name: "Helps with" }).fill("Keep my day in order, so that I can write.");
  await press(page.getByRole("button", { name: "Save", exact: true }));
  await page.getByText("Keep my day in order, so that I can write.").waitFor();

  // From here on it saves itself, each change on its own and nothing beside it.
  await card.getByLabel("At", { exact: true }).fill("06:30");
  await saved(page, hz, {
    when: { times: ["06:30"], days: ["mon", "tue", "wed", "thu", "fri"], every_minutes: null, first: null, last: null },
  });
  await card.getByRole("button", { name: "06:30, change the time of Prepare my day" }).waitFor();
  await card
    .getByRole("textbox", { name: "What should Pip do?" })
    .fill("Look at my calendar. Tell me what today brings, and where I have an hour for myself.");
  await saved(page, hz, {
    task: "Look at my calendar. Tell me what today brings, and where I have an hour for myself.",
  });
  await press(card.getByRole("switch", { name: "Also show it on my Today page" }));
  await saved(page, hz, { today: true });
  assert.deepEqual(hz.now.saved.at(-1).when.times, ["06:30"]);
  await sound("job");

  // What it runs on: the dear choice is said first, and nothing is saved before the press.
  const before = hz.now.saved.length;
  await press(card.getByText("Short name, latest start, and what it runs on"));
  const model = card.getByRole("combobox", { name: "What it runs on" });
  await model.getByRole("option", { name: "Thorough: Opus 5.6 · High" }).waitFor({ state: "attached" });
  await model.selectOption("thorough");
  await card.getByText(DEAR).waitFor();
  await sound("model-dear");
  await press(card.getByRole("button", { name: "Leave it as it is" }));
  await card.getByText(DEAR).waitFor({ state: "detached" });
  assert.equal(hz.now.saved.length, before, "a look at a choice saves nothing");
  await model.selectOption("named");
  await press(card.getByRole("radio", { name: /Opus 5\.6/ }));
  await sound("model-named");
  // The warning goes with the press, the save comes a moment later.
  const kept = page.waitForResponse((answer) => answer.url().includes("/api/heinzel/save-job"));
  await press(card.getByRole("button", { name: "Use it all the same" }));
  await kept;
  await card.getByText(DEAR).waitFor({ state: "detached" });
  assert.equal(hz.now.saved.length, before + 1);
  assert.equal(hz.now.saved.at(-1).runs_on.model, "opus");
  await press(card.getByText("Short name, latest start, and what it runs on"));

  await press(page.getByRole("button", { name: "Pip asks before looking at anything" }));
  const may = page.getByRole("region", { name: "What Pip may use" });
  await may.getByText("To let Pip read your mail and your documents, connect them in Settings first.").waitFor();
  await sound("may-nothing", may);
  await press(may.getByRole("button", { name: "Let it read: your calendars" }));
  // The card stands once: in the chat, which the press opens.
  const chat = page.getByRole("region", { name: "Chat", exact: true });
  const ask = chat.getByRole("region", { name: "Let Pip use this in its jobs?" });
  await says(ask, [
    "Reads your calendars: Ada and Family",
    "Only reads, changes and deletes nothing",
    "The text of your calendars goes to Claude, its AI",
    "Each time Pip works for you, until you take it back: inside Pip, under Customize",
  ]);
  await sound("may-ask", chat);
  assert.equal(hz.now.access.may.length, 0, "nothing counts before the press on the card");
  await press(ask.getByRole("button", { name: "Allow" }));
  await chat.getByText("Saved: it may use this in its jobs.").waitFor();
  await press(chat.getByRole("button", { name: "Close the chat" }));
  await chat.waitFor({ state: "detached" });
  await may.getByRole("button", { name: "Take back: Reads your calendars" }).waitFor();
  assert.deepEqual(hz.presses, [{ session_id: pip, ask_id: "ask-c", digest: digest("c"), yes: true }]);
  await sound("may-yes", may);

  await press(card.getByRole("button", { name: "Do it now" }));
  await card.getByText("At it now").first().waitFor();
  hz.finish();
  await press(card.getByText(/when you asked/).last());
  await card.getByText("the insurance card", { exact: false }).waitFor({ timeout: scaled(15_000) });
  await sound("run");
  await press(card.getByRole("switch", { name: "Prepare my day" }));
  await card.getByText("Off until you switch it on", { exact: false }).waitFor();
  await press(may.getByRole("button", { name: "Take back: Reads your calendars" }));
  await may.getByText("Taken back. Pip works on without it.").waitFor();
  await sound("paused");
  await press(card.getByRole("button", { name: "Remove" }));
  const sure = page.getByRole("alertdialog", { name: "Remove Prepare my day?" });
  await sure.waitFor();
  await sound("remove", sure);
  await press(sure.getByRole("button", { name: "Remove" }));
  await page.getByText("Nothing yet.", { exact: false }).waitFor();
  assert.deepEqual(errors, []);
  await context.close();
}

/** A watch over a project: twice a night, in one folder. Its times are none of the few choices, and none is lost. */
async function watch(options) {
  const hz = workspace({
    jobs: [{ job: blog, state: "on", next_run: at(5), last_run: run("run-1") }],
    access: inFolder(),
    role: "Look after my blog, so that I can write.",
    service: false,
    files: [
      {
        session_id: pip,
        request_id: "file-1",
        provider: "google",
        provenance: "principal-submitted",
        kind: "document",
        ref: "https://docs.google.com/document/d/abcdefghijk/edit",
      },
    ],
  });
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "watch", hz });
  const card = rowOf(page, blog.title);
  await card.getByText("Every day at 00:25 and 07:25").first().waitFor();
  await openRow(press, card, blog.title);
  await page.getByText("No job starts by itself, because the background service is off.").waitFor();
  const task = card.getByRole("textbox", { name: "What should Pip do?" });
  await task.fill(`${blog.task} Leave out what I know already.`);
  await saved(page, hz, { task: `${blog.task} Leave out what I know already.` });
  assert.deepEqual(hz.now.saved.at(-1), { ...blog, task: `${blog.task} Leave out what I know already.` });
  await press(card.getByText(/^(Today|Yesterday) at/).last());
  await card.getByText("the program that looks is not there", { exact: false }).waitFor();
  await press(page.getByRole("button", { name: /^Works in ~\/blog/ }));
  const may = page.getByRole("region", { name: "What Pip may use" });
  await may.getByText("Works in ~/blog by itself, with your rights and internet").waitFor();
  assert.equal(await may.getByRole("button", { name: /^Let it read/ }).count(), 0, "a folder or data, never both");
  assert.equal(await page.locator("pre").count(), 0, "no command stands anywhere");
  await sound("page");
  // What an older Heinzel still holds stands folded at the foot, and only that.
  await press(page.getByRole("tab", { name: "Done" }));
  const older = page.getByRole("region", { name: "Older records" });
  await older.getByText("Associated files").waitFor({ state: "detached" });
  await press(older.getByRole("heading", { name: "Older records" }));
  await older.getByText("Google Doc", { exact: false }).first().waitFor();
  assert.doesNotMatch(await older.textContent(), /could not|Notification drafts|Connected read|Skill draft/);
  await sound("older");
  assert.deepEqual(errors, []);
  await context.close();
}

/** Pip may work in one folder: rehearsed first, then for real. Each yes waits for the person at their Mac, and a run that
 * goes on ends with one press. */
async function folder(options) {
  const wish = asked("d", { access: inFolder(true) });
  const real = asked("e", {
    access: inFolder(),
    has: inFolder(true),
    servers: { https: ["example.org"], ssh: ["git@example.com"] },
    why: "The rehearsal went well.",
  });
  const hz = workspace({
    jobs: [{ job: blog, state: "on", next_run: at(5), last_run: null }],
    asks: [wish],
  });
  const answered = hz.answers["/api/heinzel/answer-ask"];
  let confirm = () => {};
  hz.answers["/api/heinzel/answer-ask"] = async (body) => {
    await new Promise((resolve) => {
      confirm = resolve;
    });
    return answered(body);
  };
  const asks = { ...options, view: "today", name: "folder", hz };
  const { page, context, press, sound, errors } = await opened(options.browser, asks);
  const card = page.getByRole("region", { name: "Pip asks for more access" });
  const allow = async (state) => {
    await sound(state, card);
    await press(card.getByRole("button", { name: "Allow" }));
    await page.getByText("Your Mac asks you now. Confirm there with your finger or password.").waitFor();
    assert.ok(await card.getByRole("button", { name: "Allow" }).isDisabled(), "one press is enough");
    await sound(`${state}-waits`);
    confirm();
    await page.getByText("Saved: it may use this in its jobs.").waitFor();
  };
  await says(card, [
    "Rehearses in a copy of ~/blog",
    "The folder stays as it is, and no command can send anything from this Mac",
    "After your press your Mac asks for your finger or password",
  ]);
  await allow("rehearsal");
  assert.deepEqual(errors, []);
  await context.close();

  hz.now.asks = [real];
  const next = await opened(options.browser, { ...asks, name: "folder-real" });
  const second = next.page.getByRole("region", { name: "Pip asks for more access" });
  await says(second, [
    "Works in ~/blog by itself, with your rights and internet",
    `What it works on there now: “${blog.title}”`,
    "Reaches the internet, and git with your sign-in at example.org, example.com",
    "Where git signs in with https, a command can read the password or token git uses there.",
    "Closed to it: your other folders, your apps, your other passwords and keys, and background services",
    "Told to leave to you: any spending, every message, deleting for good outside the folder.",
    "What it leaves there, such as a script or a git hook, runs with all your rights",
    "Asks nobody while it runs, up to an hour. You can stop it at any time",
  ]);
  await next.sound("asks", second);
  assert.deepEqual(next.errors, []);
  await next.context.close();

  hz.now.asks = [];
  hz.now.access = inFolder();
  const going = run("run-going", { outcome: "running", seconds: null, report: "" });
  hz.now.runs = [going];
  hz.now.jobs = [{ job: blog, state: "on", next_run: at(5), last_run: going }];
  const stopped = [];
  hz.answers["/api/heinzel/stop-chat-turn"] = (body) => {
    stopped.push(body.request_id);
    return { ...body, stopping: true, answer: null, finishing: [] };
  };
  const works = await opened(options.browser, { ...options, view: "watch", name: "folder-works", hz });
  const row = rowOf(works.page, blog.title);
  await openRow(works.press, row, blog.title);
  await works.sound("runs", row);
  await works.press(row.getByRole("button", { name: "Stop", exact: true }));
  await row.getByRole("button", { name: "Stopping …" }).waitFor();
  assert.deepEqual(stopped, ["run-going"]);
  assert.deepEqual(works.errors, []);
  await works.context.close();
}

/** Every job says by name what it runs on: one that somebody chose, one from before, and one whose version is gone. */
async function ranOn(options) {
  const named = (words, more = {}) => ({ words, now: null, chosen: "", why: "", instead: "", problem: null, ...more });
  const GONE = "Sonnet 5.5 is not offered any more, so it runs on Sonnet 5.6, medium.";
  const DEARER = "Haiku 5.5 is not offered any more, so it runs on Sonnet 5.6, low. That costs clearly more.";
  const view = (job, runs_on, hours) => ({ job, state: "on", next_run: at(hours), last_run: run("run-1"), runs_on });
  const hz = workspace({
    jobs: [
      view(meals, named("Haiku 5.5, low"), 2),
      view(talks, named("Opus 5.6, high", { chosen: "Opus 5.6, high", why: "A wrong question hurts." }), 4),
      view(
        blog,
        named("Sonnet 5.6, medium", { chosen: "Sonnet 5.5, medium", why: "It judges a page.", instead: GONE }),
        5,
      ),
    ],
    own: [
      {
        ...{
          entry_id: "own-choir",
          line: "Reminds you of the choir, every Wednesday at 18:00",
          prompt: "Remind them.",
        },
        ...{ state: "on", next_at: at(6), done: 0, by_person: false, after_reading: false, standing: false },
        runs_on: named("Sonnet 5.6, low", { chosen: "Haiku 5.5, low", instead: DEARER }),
      },
    ],
  });
  hz.now.runs = [
    run("run-1", { ran_on: runsOn("claude-sonnet-5-6", "Sonnet 5.6", "medium") }),
    run("run-0", { ran_on: runsOn("claude-sonnet-5-5", "Sonnet 5.5", "medium") }),
  ];
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "ran-on", hz });
  await rowOf(page, meals.title).getByText("Runs on Haiku 5.5, low").waitFor();
  await rowOf(page, talks.title).getByText("Runs on Opus 5.6, high").waitFor();
  const card = rowOf(page, blog.title);
  await card.getByText(GONE).waitFor();
  await page.getByText(DEARER).waitFor(); // on the closed row of its own schedule
  await sound("list");
  await openRow(press, card, blog.title);
  await card.getByText("Chosen for it: Sonnet 5.5, medium").waitFor();
  await card.getByText("Why this one: It judges a page.").waitFor();
  for (const [index, words] of ["Ran on Sonnet 5.6 · Medium", "Ran on Sonnet 5.5 · Medium"].entries()) {
    await press(
      card
        .locator("details > summary")
        .filter({ hasText: / at \d\d:\d\d/ })
        .nth(index),
    );
    await card.getByText(words).waitFor();
  }
  await sound("open");
  await press(card.getByText("Short name, latest start, and what it runs on"));
  await card.getByRole("combobox", { name: "What it runs on" }).selectOption("named");
  await press(card.getByRole("radio", { name: /^Sonnet 5\.6/ }));
  const efforts = card.getByRole("radiogroup", { name: "Effort" });
  await efforts.getByRole("radio", { name: "Extra high" }).waitFor();
  const cut = await efforts
    .locator("button > span")
    .evaluateAll((all) => all.filter((one) => one.scrollWidth > one.clientWidth).map((one) => one.textContent));
  assert.deepEqual(cut, [], `every effort is there to read at ${options.width}`);
  await sound("efforts", efforts);
  assert.deepEqual(errors, []);
  await context.close();
  await chosenBefore(options);
}

/** A card about a job whose version is gone: what was chosen is not what does it now. */
async function chosenBefore(options) {
  const chosen = (model, title, effort) => ({ model, title, effort, access: "claude-code", tier: null, why: "" });
  const was = { ...talks, runs_on: chosen("claude-haiku-5-4", "Haiku 5.4", "low") };
  const wish = asked("f", { was, job: { ...talks, runs_on: chosen("opus", "Opus", "max") } });
  const hz = workspace({ jobs: [{ job: was, state: "on", next_run: at(5), last_run: null }], asks: [wish] });
  const opening = { ...options, view: "today", name: "ran-on-card", hz };
  const { page, context, sound, errors } = await opened(options.browser, opening);
  const card = page.getByRole("region", { name: `Pip wants to change its job “${talks.title}”` });
  await card.getByText("Opus (version not known yet) · Max").waitFor();
  await card.getByText("Chosen until now: Haiku 5.4 · Low").waitFor();
  await card.getByText("Now it runs on Haiku 5.5.").waitFor();
  await sound("asks");
  assert.deepEqual(errors, []);
  await context.close();
  await onlyJob(options);
}

/** A card for the only job of a Heinzel names that job, and the model that answers where hz asks for another one. */
async function onlyJob(options) {
  const [job] = kuno.jobs;
  const runs_on = { model: "claude-opus-5-5", title: "Opus 5.5", effort: "max", access: null, tier: null, why: "" };
  const anton = { session_id: born, name: "Anton", job_id: job.job_id, several: false, state: null };
  const wish = asked("g", {
    ...{ look: kuno.appearance, touches: [job], was: job },
    other: { ...anton, job: { ...job, runs_on } },
  });
  const hz = workspace({ asks: [wish] });
  const warning =
    "Opus 5.7 answers when hz asks for Opus 5.5. This job will cost clearly more than now. Opus 5.7 costs clearly more than Haiku 5.5 for the same work.";
  const would = runsOn("claude-opus-5-7", "Opus 5.7", "max");
  hz.answers["/api/heinzel/job-model"] = (_, query) => ({ ...jobModel(query), would, costs_more: true, warning });
  const opening = { ...options, view: "today", name: "ran-on-only", hz };
  const { page, context, sound, errors } = await opened(options.browser, opening);
  const card = page.getByRole("region", { name: `Change Anton, “${job.title}”?` });
  await card.getByText("Opus 5.5 · Max").waitFor();
  await card.getByText(warning).waitFor();
  await sound("asks", card);
  assert.deepEqual(errors, []);
  await context.close();
}

/** Pip may use a place by its name: first it only looks, then it also prepares changes, each yes on a card. */
async function place(options) {
  const names = [
    { place: "hz", name: "Heinzelmännchen" },
    { place: "plugin:heinzel-weather", name: "Weather" },
    { place: "mcp:town-library", name: "Town Library" },
  ];
  const hz = workspace({
    jobs: [{ job: talks, state: "on", next_run: at(5), last_run: null }],
    access: read("calendar"),
  });
  const answered = hz.answers["/api/heinzel/ask-access"];
  hz.answers["/api/heinzel/job-places"] = () => names;
  hz.answers["/api/heinzel/ask-access"] = ({ access }) =>
    answered({
      access: {
        may: access.may.map((may) =>
          may.kind === "tools"
            ? {
                ...may,
                name: "Town Library",
                looks: ["opening hours", "find book"],
                prepares: may.changes ? ["reserve book"] : [],
                stamp: digest("e"),
                behind: "library-mcp",
                known: ["a".repeat(32), "b".repeat(32)],
              }
            : may,
        ),
      },
    });
  const { page, context, press, sound, errors } = await opened(options.browser, {
    ...options,
    view: "watch",
    name: "place",
    hz,
  });
  await press(page.getByRole("button", { name: /^Pip may (look at|use)|^Pip asks before|^Works in/ }));
  const may = page.getByRole("region", { name: "What Pip may use" });
  await press(may.getByRole("button", { name: "Let it use something else" }));
  await may.getByRole("button", { name: "Open Connectors" }).waitFor();
  await says(may, ["what else you connected in the Claude app are not listed"]);
  await sound("list", may);
  await press(may.getByRole("button", { name: "Let it look things up in Town Library" }));
  // The card stands once: in the chat, which the press opens.
  const chat = page.getByRole("region", { name: "Chat", exact: true });
  const ask = chat.getByRole("region", { name: "Let Pip use this in its jobs?" });
  await says(ask, [
    "Looks things up in Town Library",
    "Town Library says these only read: opening hours, find book. hz can’t check that.",
    "Reads your calendars",
  ]);
  assert.equal(await ask.getByText("Only reads", { exact: false }).count(), 0, "a look-up is more than reading");
  await press(ask.getByText("What exactly"));
  await ask.getByText("Set up in Claude as “town-library”, and what answers is library-mcp").waitFor();
  await sound("look", ask);
  await press(ask.getByRole("button", { name: "Allow" }));
  await press(chat.getByRole("button", { name: "Close the chat" }));
  await chat.waitFor({ state: "detached" });
  await may.getByRole("button", { name: /^Take back: Looks things up in Town Library/ }).waitFor();
  await press(may.getByRole("button", { name: "Let it prepare changes in Town Library" }));
  await says(ask, ["Looks things up in Town Library and prepares changes there. Each change waits for your press"]);
  await press(ask.getByRole("button", { name: "Allow" }));
  await press(chat.getByRole("button", { name: "Close the chat" }));
  await chat.waitFor({ state: "detached" });
  await may.getByText(/prepares changes there/).waitFor();
  await sound("changes", may);
  assert.equal(hz.now.access.may.length, 2, "one entry for each thing it may use");
  assert.deepEqual(errors, []);
  await context.close();
}

/** Its jobs have used up their day: what that means, the one press that goes on, and how much it may be. */
async function held(options) {
  const hz = workspace({ jobs: [{ job: talks, state: "on", next_run: at(9), last_run: run("run-1") }] });
  hz.now.limit = { ...hz.now.limit, used_usd: 1.024, counted_usd: 1.024, until: at(9) };
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "held", hz });
  const why = "Paused until tomorrow: its jobs used about $1.02 today at list prices, and their limit is $1.00 a day.";
  await page.getByText(why).waitFor();
  await sound("paused");
  await press(page.getByRole("button", { name: "Go on today" }));
  await page.getByText(why).waitFor({ state: "detached" });
  assert.equal(hz.now.limit.went_on, 1);
  const costs = page.getByRole("listitem").filter({ hasText: /^Your subscription/ });
  await press(costs.getByRole("button", { name: /^Your subscription/ }));
  await says(costs, [
    "Used this month, at the AI's list prices.",
    "about 86 cents for 20 runs",
    "A run that has begun is",
  ]);
  assert.doesNotMatch(await costs.textContent(), /price hz doesn't know|Price not known/);
  // The select changes before the server sees the new limit.
  const savedLimit = page.waitForResponse((response) => response.url().endsWith("/api/heinzel/limit-jobs"));
  await costs.getByRole("combobox", { name: "What its jobs may use in a day" }).selectOption("Up to $5.00");
  assert.ok((await savedLimit).ok());
  await page.waitForFunction(() => document.querySelector('select[id] option[value="5"]:checked'));
  assert.equal(hz.now.limit.usd, 5);
  await costs.getByText("You let them go on today: about $1.02 used so far.").waitFor();
  await sound("limit", costs);
  assert.deepEqual(errors, []);
  await context.close();

  // Said in the chat, more than before is a card, and its press is the yes.
  const day = { usd: 8, no_limit: false, go_on: false };
  const said = workspace({
    jobs: [{ job: talks, state: "on", next_run: at(9), last_run: run("run-1") }],
    asks: [asked("a", { day })],
  });
  const chat = await opened(options.browser, { ...options, view: "held", name: "held-ask", hz: said });
  await chat.press(chat.page.getByRole("button", { name: "Answer in the chat" }));
  const card = chat.page.getByRole("region", { name: "Pip asks for another limit" });
  await says(card, [
    "Up to $8.00. Until now: Up to $1.00.",
    "up to $7.88 more today: about $8.00",
    "On a plan that is no bill",
  ]);
  await chat.sound("asks", card);
  await chat.press(card.getByRole("button", { name: "Allow" }));
  await chat.page.getByText("Saved: its jobs may use up to $8.00 a day.").waitFor();
  assert.equal(said.now.limit.usd, 8);
  assert.deepEqual(chat.errors, []);
  await chat.context.close();
}

/** Leading a team: Pip asks on Today for one thing more, the text changes under the press, and the new one gets a yes. */
async function today(options) {
  const wish = asked("a", {
    why: "You looked into the issues before every one-to-one last week. I could do it on Monday morning.",
    access: read("calendar", "work-items"),
    has: read("calendar"),
  });
  const newer = { ...wish, ask_id: "ask-b", digest: digest("b"), why: "I need the issues for your one-to-ones." };
  const hz = workspace({
    jobs: [{ job: talks, state: "on", next_run: at(5), last_run: null }],
    access: read("calendar"),
    asks: [wish],
    refuse: { old: wish.digest, next: newer },
  });
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "today", hz });
  const card = page.getByRole("region", { name: "Pip asks for more access" });
  await card.waitFor();
  const text = await says(card, [wish.why]);
  const order = ["New", "Reads your issues", "It may use already", "Reads your calendars"].map((part) =>
    text.indexOf(part),
  );
  assert.deepEqual(
    order,
    order.toSorted((one, other) => one - other),
    "what is new stands first",
  );
  await sound("asks");
  await press(card.getByRole("button", { name: "Allow" }));
  await card.getByText("This question has changed.", { exact: false }).waitFor();
  await card.getByText(newer.why).waitFor();
  await sound("changed", card);
  await press(card.getByRole("button", { name: "Allow" }));
  await page.getByText("Saved: it may use this in its jobs.").waitFor();
  assert.deepEqual(
    hz.presses.map(({ digest: named, yes }) => [named, yes]),
    [
      [digest("a"), true],
      [digest("b"), true],
    ],
  );
  assert.deepEqual(errors, []);
  await context.close();
}

/** Once it read private data, a Heinzel asks before it changes its own job: old and new stand side by side. */
async function change(options) {
  const task = `${talks.task}\nSay in one line whom I have not talked to for two weeks.`;
  const wish = asked("f", {
    after_reading: true,
    has: read("calendar"),
    was: talks,
    job: { ...talks, task, when: { ...talks.when, days: ["mon", "thu"], times: ["07:30"] }, today: true },
  });
  const hz = workspace({
    jobs: [{ job: talks, state: "on", next_run: at(5), last_run: null }],
    access: read("calendar"),
    asks: [wish],
  });
  const { page, context, press, sound, errors } = await opened(options.browser, {
    ...options,
    view: "today",
    name: "change",
    hz,
  });
  const card = page.getByRole("region", { name: `Pip wants to change its job “${talks.title}”` });
  await card.getByText("so somebody else may have had a say in it.", { exact: false }).waitFor();
  await says(card, [
    task,
    "Only the marked words are new, all others stay.",
    "Mondays and Thursdays at 07:30",
    "Until now: Mondays at 08:00",
  ]);
  assert.equal(await card.getByText("Everything else about it stays as it is.").count(), 1);
  await sound("asks");
  await press(card.getByRole("button", { name: "Change it" }));
  await page.getByText(`Saved: “${talks.title}”: another task.`).waitFor();
  assert.deepEqual(
    hz.presses.map(({ digest: named, yes }) => [named, yes]),
    [[digest("f"), true]],
  );
  assert.deepEqual(errors, []);
  await context.close();
}

/** What hz sets for each run: on both cards word for word, on the page to read, with a day of the month to choose. */
async function fixed(options) {
  const setup = {
    fixed: [
      { name: "REHEARSAL", value: "1" },
      { name: "RUN", value: "{run}" },
    ],
    ask_first: "tools/may-run --today",
  };
  const was = { ...talks, setup: { ...setup, fixed: [{ name: "REHEARSAL", value: "0" }], ask_first: "" } };
  const months = { ...talks.when, days: [], of_month: ["last"], not_after: "10:00" };
  const wish = asked("d", { was, job: { ...talks, setup, when: months } });
  const born = { ...kuno, jobs: [{ ...kuno.jobs[0], setup }] };
  const hz = workspace({
    jobs: [{ job: { ...talks, setup, when: months }, state: "on", next_run: at(5), last_run: null }],
    asks: [wish, asked("e", { heinzel: born })],
  });
  const cards = await opened(options.browser, { ...options, view: "today", name: "fixed", hz });
  const card = cards.page.getByRole("region", { name: `Pip wants to change its job “${talks.title}”` });
  await card.waitFor();
  await says(card, [
    "On the last day of each month at 08:00, if missed not after 10:00",
    "REHEARSAL=1",
    "RUN={run}",
    "REHEARSAL=0",
    "tools/may-run --today",
  ]);
  await says(cards.page.getByRole("region", { name: "Kuno", exact: true }), ["REHEARSAL=1", "tools/may-run --today"]);
  await cards.sound("cards");
  assert.deepEqual(cards.errors, []);
  await cards.context.close();

  hz.now.asks = [];
  const { page, context, press, sound, errors } = await opened(options.browser, {
    ...options,
    view: "day",
    name: "fixed",
    hz,
  });
  const row = rowOf(page, talks.title);
  await row.getByText("On the last day of each month, if missed not after 10:00", { exact: false }).waitFor();
  await openRow(press, row, talks.title);
  await row.getByText("tools/may-run --today").waitFor();
  await press(row.getByText("Short name, latest start, and what it runs on"));
  await sound("page", row);
  await row.getByRole("combobox", { name: "On", exact: true }).selectOption("1");
  await saved(page, hz, { when: { ...talks.when, days: [], of_month: ["1"], not_after: "10:00" } });
  assert.deepEqual(errors, []);
  await context.close();
}

/** The same for what it is there for: a page it has read may have asked for it, so a no leaves all as it is. */
async function role(options) {
  const words = "Looks after your blog, and sends every text to another reader first.";
  const wish = asked("e", { after_reading: true, role: { words }, was_role: "Looks after your blog." });
  const hz = workspace({ role: "Looks after your blog.", asks: [wish] });
  const { page, context, press, sound, errors } = await opened(options.browser, {
    ...options,
    view: "today",
    name: "role",
    hz,
  });
  const card = page.getByRole("region", { name: "Pip wants to change what it is there for" });
  await card.getByText("so somebody else may have had a say in it.", { exact: false }).waitFor();
  await says(card, [words, "Until now: Looks after your blog."]);
  await sound("asks");
  await press(card.getByRole("button", { name: "Leave it as it is" }));
  await card.waitFor({ state: "detached" });
  assert.deepEqual(
    hz.presses.map(({ digest: named, yes }) => [named, yes]),
    [[digest("e"), false]],
  );
  assert.deepEqual(errors, []);
  await context.close();
}

const born = "hz-01ARZ3NDEKTSV4RRFFQ69G5FBB";
const kuno = {
  name: "Kuno",
  role: "Tells you the time, once an hour.",
  appearance: { age: "old", beard: "long", hat: "ochre", shirt: "blue", build: "round", accessories: [] },
  access: read(),
  jobs: [
    {
      job_id: "job-time",
      title: "Tell the time",
      task: "Send me a notification with the current time.",
      when: { times: [], days: [], every_minutes: 60, first: null, last: null },
      tell: "every-time",
      with_sound: false,
      today: false,
      thinking: null,
      runs_on: {
        ...{ model: "claude-haiku-4-5", title: "Haiku 4.5", effort: "low", access: null, tier: "low" },
        why: "It only tells the time.",
      },
    },
  ],
};
const helga = {
  name: "Helga",
  role: "Reads your mail and your calendars and writes you a short brief for the day.",
  appearance: { age: "grown", beard: "none", hat: "green", shirt: "rose", build: "regular", accessories: ["scarf"] },
  access: read("mail", "calendar"),
  jobs: [
    {
      job_id: "job-brief",
      title: "Morning brief",
      task: "Look at my mail and my calendars. Say what is on today, which mails need an answer and what to watch out for.",
      when: { times: ["07:00"], days: [], every_minutes: null, first: null, last: null },
      tell: "never",
      with_sound: false,
      today: true,
      thinking: null,
    },
  ],
};

/** The first thing anybody asks for: a Heinzel made in the chat, with one card and one press. */
async function created(options) {
  for (const [heinzel, wish, reply, facts, after] of [
    [
      kuno,
      "Create a Heinzel that pushes a notification with the current time, once an hour.",
      "This is who I would suggest. One press and it begins.",
      [
        "Every hour, on the hour, day and night",
        "A notification each time, on th", // this Mac; on a phone, the Mac hz runs on
        "Needs no access to anything of yours",
        "Uses a little of your Claude plan",
        "Change, pause or retire Kuno at any time",
      ],
      /^Created\. The first notification is on its way, the next one comes (tomorrow )?at \d\d:\d\d\.$/,
    ],
    [
      helga,
      "Create a calendar assistant, let's call her Helga. She writes me a brief every morning from my mail and my calendars.",
      "You named no time, so I suggest 07:00.",
      [
        "Morning brief, every day at 07:00",
        "Shows its report on your Today page",
        "Reads your mail: Larch Mail",
        "Reads your calendars: Ada and Family",
        "Only reads, changes and deletes nothing",
        "The text of your mail and your calendars goes to Claude, its AI",
        "Uses a little of your Claude plan",
        "Change, pause or retire Helga at any time",
      ],
      /^Created\. Helga is writing the first report for your Today page, the next one comes (tomorrow )?at \d\d:\d\d\.$/,
    ],
  ]) {
    const said = (seq, role, text) => ({ id: `m${seq}`, seq, role, text, status: "completed", at: at(0) });
    const hz = workspace({
      asks: [asked("e", { heinzel })],
      messages: [said(1, "user", wish), said(2, "assistant", reply)],
    });
    const name = heinzel.name.toLowerCase();
    const { page, context, press, sound, errors } = await opened(options.browser, {
      ...options,
      view: "chat",
      name,
      hz,
    });
    const card = page.getByRole("region", { name: heinzel.name, exact: true });
    await card.waitFor();
    await card.getByText("Uses a little of your Claude plan").waitFor();
    await says(card, [heinzel.role, ...facts]);
    assert.deepEqual(await card.getByRole("button").allTextContents(), [`Create ${heinzel.name}`, "Not now"]);
    assert.equal(await card.getByRole("textbox").count(), 0, "nothing on the card is typed into");
    await sound("card", card);
    for (const words of [heinzel.jobs[0].title, heinzel.jobs[0].task]) {
      assert.ok(
        await card.getByText(words, { exact: true }).isVisible(),
        `the yes covers it, so it is shown: ${words}`,
      );
    }
    await press(card.getByRole("button", { name: `Create ${heinzel.name}` }));
    await page.getByText(after).waitFor();
    assert.deepEqual(hz.presses, [{ session_id: pip, ask_id: "ask-e", digest: digest("e"), yes: true }]);
    const link = page.getByRole("link", { name: `Open ${heinzel.name}` });
    assert.equal(await link.getAttribute("href"), `/heinzel/${born}`);
    await page.getByText(`You can change, pause or retire ${heinzel.name} at any time.`).waitFor();
    await sound("created", link);
    assert.deepEqual(errors, []);
    await context.close();
  }
}

const BRIEF = `Good morning. **Two meetings, and an hour for yourself** before noon.

## On today

- 09:30 The team, 30 minutes. The agenda is empty; last week you wanted to talk about the holidays.
- 14:00 The dentist, Lindenweg 4. Leave at 13:35, and take the insurance card.
- 18:30 Nele plays the flute at school. It stands in the family calendar only.

## Mails that need an answer

- Jonas asks whether Saturday at ten is still fine.
- The landlord wants to read the meters on [one of three days](https://example.org/meters), and an answer by Friday.

## What to watch out for

The dentist and the call with the bank overlap by a quarter of an hour. I could not read the mailbox *post@example.org*, so something may be missing from it.`;
const POST = `We baked bread for the street again, forty loaves in one afternoon.

What we learned: start the dough the evening before, and ask three neighbours for their ovens. **Nobody needs a big kitchen for this.**

The next one is on 7 March, from noon.`;
const widget = (name, order, shown) => ({
  id: `heinzel:${name}`,
  module: "heinzel",
  plugin: null,
  order,
  refresh: 60,
  slots: { today: true },
  problem: null,
  views: null,
  selected: null,
  menu_bar: null,
  title: shown.title ?? shown.label,
  detail: null,
  widget: shown,
});
/** As the server sends a whole text: a card with its start for an older app, and the text it stands for. */
const whole = (text) => ({
  kind: "card",
  title: text.title,
  body: text.text.slice(0, 280),
  tone: "neutral",
  icon: null,
  actions: text.actions ?? [],
  size: null,
  whole: { kind: "text", actions: [], size: null, ...text },
});

/** On Today a report stands whole, with who wrote it and when; a press opens that chat. */
async function report(options) {
  const by = ({ name, appearance }) => ({ session_id: pip, name, look: appearance });
  const early = { kind: "time", at: nextFull(24, -24, 12) };
  const button = (label, icon) => ({ label, icon, effect: { kind: "navigate", path: "/plugins" } });
  const hz = workspace({
    widgets: [
      widget("brief", 1, whole({ title: "Morning brief", text: BRIEF, made_at: early, heinzel: by(helga) })),
      widget(
        "post",
        2,
        whole({
          title: "A post that waits for you",
          text: POST,
          made_at: early,
          heinzel: by(kuno),
          actions: [
            button("Publish", "rocket"),
            button("Say what to change", "message-square"),
            button("Not now", "clock"),
          ],
        }),
      ),
      widget("rain", 3, { kind: "metric", label: "Rain today", value: "20%", delta: "Dry until six", tone: "neutral" }),
    ],
  });
  const { page, context, press, sound, errors } = await opened(options.browser, {
    ...options,
    view: "today",
    name: "report",
    hz,
  });
  const card = page.locator('[data-widget="heinzel:brief"]');
  await card.getByText("The dentist and the call with the bank overlap", { exact: false }).waitFor();
  await card.getByText(/^Helga, (today|yesterday) at \d\d:\d\d$/).waitFor();
  const cut = await card.evaluate(
    (node) =>
      [node, ...node.querySelectorAll("*")]
        .filter((one) => getComputedStyle(one).overflowY !== "visible" && one.scrollHeight > one.clientHeight + 1)
        .filter((one) => !one.closest("svg, [data-heinzel]")).length,
  );
  assert.equal(cut, 0, "the text stands whole, with nothing to scroll in the card");
  const post = page.locator('[data-widget="heinzel:post"]');
  for (const label of ["Publish", "Say what to change", "Not now"])
    await post.getByRole("button", { name: label }).waitFor();
  await sound("whole");
  await press(card.getByRole("button", { name: "Open the chat with Helga" }).last());
  await page.getByRole("region", { name: "Chat" }).getByText("What can I do for you?").waitFor();
  assert.deepEqual(errors, []);
  await context.close();
}

const LATE = "The run of Fri, 07:00 did not get done: Your calendar did not answer. This is the report before it.";
const MEALS = `Seven dinners, and one large shopping trip on Saturday.

${["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
  .map(
    (day, index) => `## ${day}

- ${["Lentil soup with bread", "Pancakes, Nele's wish", "Fish with potatoes", "Leftovers, because of the flute lesson", "Pizza from the oven", "A stew that cooks by itself", "Roast vegetables for six"][index]}
- On the table at ${["18:30", "18:30", "19:00", "17:15", "19:00", "18:30", "13:00"][index]}, for ${index === 6 ? "six" : "four"}
- At the stove: ${["Ada", "Nele", "Kim", "nobody", "all of us", "Ada", "Kim"][index]}
- Buy fresh on the way home: ${["carrots", "eggs", "fish", "nothing", "basil", "parsnips", "cream"][index]}`,
  )
  .join("\n\n")}`;

/** The reports of several jobs share one card; a long one shows its start, and all of it on a press. */
async function reports(options) {
  const at = (hours) => ({ kind: "time", at: nextFull(24, hours, 12) });
  const by = ({ name, appearance }) => ({ session_id: pip, name, look: appearance });
  const views = [
    {
      id: "job-brief",
      label: "Helga: Morning brief",
      detail: null,
      widget: whole({ title: "Morning brief", text: BRIEF, made_at: at(-24), heinzel: by(helga) }),
    },
    {
      id: "job-meals",
      label: "Kuno: What we eat",
      detail: null,
      widget: whole({ title: "What we eat", text: MEALS, notes: [LATE], made_at: at(-48), heinzel: by(kuno) }),
    },
  ];
  const hz = workspace({ widgets: [{ ...widget("job-reports", 1, views[0].widget), views }] });
  const { page, context, press, sound, errors } = await opened(options.browser, {
    ...options,
    view: "today",
    name: "reports",
    hz,
  });
  const card = page.locator('[data-widget="heinzel:job-reports"]');
  await card.getByRole("group", { name: "Reports of your Heinzels" }).waitFor();
  await sound("first", page.getByRole("region", { name: "Today" }));
  const strip = await card.locator("[data-view-strip]").elementHandle();
  /** Choose a view by its dot and wait until it has slid in: a press on it before that stops the strip on its way. */
  const show = async (label) => {
    await press(card.getByRole("tab", { name: label }));
    const at = views.findIndex((view) => view.label === label);
    await page.waitForFunction(
      ([node, place]) => Math.abs(node.scrollLeft - place * node.clientWidth) < 2,
      [strip, at],
    );
  };
  await show("Kuno: What we eat");
  const all = card.getByRole("button", { name: "Read all of it" });
  await all.waitFor();
  const text = card.locator("[data-folded]").last();
  assert.ok((await text.boundingBox()).height <= 513, "the start of it, not a wall of text");
  await sound("folded", page.getByRole("region", { name: "Today" }));
  await press(all);
  const last = card.getByText("Buy fresh on the way home: cream");
  await last.waitFor();
  const cut = await last.evaluate((node) => {
    const strip = node.closest("[data-view-strip]").getBoundingClientRect();
    return node.getBoundingClientRect().bottom - strip.bottom;
  });
  assert.ok(cut <= 0, "all of it stands in the card");
  await sound("whole", page.getByRole("region", { name: "Today" }));
  // The short report beside it leaves no hole: the long one folds while it doesn't show.
  await show("Helga: Morning brief");
  await page.waitForFunction((node) => node.getBoundingClientRect().height < 620, await card.elementHandle());
  await show("Kuno: What we eat");
  await press(card.getByRole("button", { name: "Show less" }));
  await all.waitFor();
  // The dot shows the view that is shown, whoever moves the strip: Tab reaches into a view that is still sliding in.
  await show("Helga: Morning brief");
  await card.getByRole("tab", { name: "Kuno: What we eat" }).press("Enter");
  for (let step = 0; step < 2; step++) await page.keyboard.press("Shift+Tab");
  await page.waitForFunction((node) => Math.abs(node.scrollLeft - node.clientWidth) < 2, strip);
  assert.equal(await card.getByRole("tab", { selected: true }).getAttribute("aria-label"), "Kuno: What we eat");
  assert.deepEqual(errors, []);
  await context.close();
}

/** Heinzels can't work through every AI yet: the chat says so before anybody types, and shows where to change it. */
async function otherAi(options) {
  const hz = workspace({ ai: "codex" });
  const { page, context, sound, errors } = await opened(options.browser, { ...options, view: "chat", name: "ai", hz });
  await page.getByText("Pip can’t answer through Codex.").waitFor();
  const choose = page.getByRole("link", { name: "Open Settings, AI" });
  assert.match(await choose.getAttribute("href"), /[?&]settings=ai$/);
  assert.ok(await page.getByRole("textbox", { name: "Message Pip" }).isEnabled());
  await sound("other", choose);
  assert.deepEqual(errors, []);
  await context.close();
  // Inside it the jobs wait for the same reason, said once, with the same way out.
  const waiting = workspace({ ai: "codex", jobs: [{ job: talks, state: "on", next_run: at(5), last_run: null }] });
  const its = await opened(options.browser, { ...options, view: "page", name: "ai-page", hz: waiting });
  await its.page.getByText("Heinzels can't work through Codex yet.").first().waitFor();
  await its.page.getByRole("link", { name: "Open Settings, AI" }).waitFor();
  assert.equal(await its.page.getByText(/^Runs next/).count(), 0, "no next run is promised");
  await its.sound("waits");
  assert.deepEqual(its.errors, []);
  await its.context.close();
}

/** In the chat a run is one line; what hz can't do yet is a sentence, and a no still goes through. */
async function chat(options) {
  const TASK = "Look at my calendar and prepare my day.";
  const began = { run_id: "run-1", job_id: "job-day", title: "Prepare my day", meant_for: "2026-03-03T06:00:00Z" };
  const said = (seq, role, text, more = {}) => ({ id: `m${seq}`, seq, role, text, status: "completed", ...more });
  const hz = workspace({
    asks: [
      asked("e", {
        why: "The meals are a work of their own, and I would forget them beside your days.",
        heinzel: {
          name: "Mo",
          role: "Plan what we eat, so that nobody has to think of it at six.",
          appearance: {},
          access: read("calendar"),
          jobs: [meals],
        },
      }),
    ],
    messages: [
      said(1, "user", TASK, { at: "2026-03-03T06:00:03Z", job_run: { ...began, outcome: "done" } }),
      said(2, "assistant", DAY, { turn_id: "t1", at: "2026-03-03T06:00:41Z" }),
      said(3, "user", TASK, {
        at: "2026-03-04T06:00:03Z",
        job_run: { ...began, run_id: "run-2", meant_for: "2026-03-04T06:00:00Z", outcome: "failed" },
      }),
    ],
  });
  hz.now.runs = [run("run-2", { outcome: "failed", reason: "Your calendar did not answer.", report: "" })];
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "chat", hz });
  await page.getByText("Prepare my day, 07:00", { exact: true }).first().waitFor();
  const failed = page.getByText("Your calendar did not answer.");
  await failed.waitFor();
  await sound("lines", failed);
  assert.equal(await page.getByText(TASK).count(), 0, "the task is not a message");
  const card = page.getByRole("region", { name: /Mo/ }).last();
  await card.getByText("Plan what we eat, so that nobody has to think of it at six.").waitFor();
  await sound("another", card);
  await press(card.getByRole("button", { name: "Create Mo" }));
  await card.getByText(`${NOT_YET}.`).waitFor();
  await sound("not-yet", card);
  await press(card.getByRole("button", { name: "Not now" }));
  await page.getByText("Nothing was changed.").waitFor();
  assert.deepEqual(errors, []);
  await context.close();
}

/** Nobody to talk to yet: a message box, and the first message makes one, whose card comes into view by itself. */
async function first(options) {
  const WISH = "Create a Heinzel that pushes a notification with the current time, once an hour.";
  const messages = [];
  const hz = workspace({ messages });
  const { "/api/heinzel/sessions": listed, "/api/heinzel/new-chat": made } = hz.answers;
  const wanted = [];
  const others = [
    { session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FB1", name: "Berta", state: "awake", activity: "idle" },
    { session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FB2", name: "Ole", state: "retired", activity: "idle" },
  ];
  Object.assign(hz.answers, {
    "/api/heinzel/list": () => ({ directories: [], filtered: false, heinzelmaennchen: [], next: [] }),
    "/api/heinzel/sessions": () => (wanted.length ? listed() : { sessions: [] }),
    "/api/heinzel/new-chat": (body) => {
      wanted.push(body);
      return made();
    },
    "/api/heinzel/chat": ({ request_id, message }) => {
      messages.push({ id: request_id, seq: 1, role: "user", text: message, status: "pending", at: at(0) });
      return { session_id: pip, request_id, disposition: "queued", inbox_position: 1 };
    },
    // Streamed: the answer is the last event.
    "/api/stream/heinzel/answer-chat": ({ request_id }) => {
      messages[0].status = "completed";
      // Longer than a screen: without a hand on the page the card would stay below the edge.
      const text = Array(12)
        .fill("This is who I would suggest. One press and it begins. You can change its words and its time later.")
        .join("\n\n");
      messages.push({ id: "m2", seq: 2, role: "assistant", text, status: "completed", turn_id: "t1", at: at(0) });
      hz.now.asks = [asked("e", { heinzel: kuno })];
      const answer = { session_id: pip, request_id, message: { role: "assistant", text } };
      return { events: `event: result\ndata: ${JSON.stringify({ data: answer })}\n\n` };
    },
  });
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "list", hz });
  const box = page.getByRole("textbox", { name: "What should Helmi do for you?" });
  await box.waitFor();
  assert.deepEqual(
    await page.getByRole("button").allTextContents(),
    [
      "Send",
      "Every morning at 7: one good thought for the day",
      "Every Sunday at 18:00: dinners for the week, and what to buy",
      "Every Friday at 17:00: three questions about my week",
    ],
    "no name and no look to choose, only to say",
  );
  await sound("fresh");
  await box.fill(WISH);
  await press(page.getByRole("button", { name: "Send", exact: true }));
  const card = page.getByRole("region", { name: "Kuno", exact: true });
  await card.waitFor();
  await card.getByText("Uses a little of your Claude plan").waitFor();
  const create = card.getByRole("button", { name: "Create Kuno" });
  // Its buttons stand in the conversation's own scroll area, above the composer, without a hand on the page.
  await page.waitForFunction(() => {
    const [button] = [...document.querySelectorAll("button")].filter((one) => one.textContent === "Create Kuno");
    const scroller = button?.closest(".overflow-y-auto");
    const list = scroller?.getBoundingClientRect();
    const own = button?.getBoundingClientRect();
    return own && scroller.scrollTop > 0 && own.top >= list.top && own.bottom <= list.bottom;
  });
  assert.equal(await page.getByText("Not answered").count(), 0);
  assert.equal(wanted.length, 1);
  assert.equal(messages[0].text, WISH);
  await sound("first-card", create);
  assert.deepEqual(errors, []);
  await context.close();
  // The same page later: each with its picture, its name and what it does next.
  hz.now.asks = [];
  hz.now.jobs = [{ job: kuno.jobs[0], state: "on", next_run: nextFull(1), last_run: null }];
  const mine = hz.answers["/api/heinzel/jobs"];
  Object.assign(hz.answers, {
    "/api/heinzel/sessions": () => ({
      sessions: [...listed().sessions, ...others.map((one) => ({ ...listed().sessions[0], appearance: {}, ...one }))],
    }),
    "/api/heinzel/jobs": (body, query) => ({
      ...mine(body, query),
      session_id: query.get("session_id"),
      ...(query.get("session_id") === pip ? {} : { jobs: [], asks: [] }),
    }),
  });
  const later = await opened(options.browser, { ...options, view: "list", hz });
  await later.page.getByRole("link", { name: /^Pip Next: (today|tomorrow) at \d\d:\d\d$/ }).waitFor();
  await later.page.getByRole("link", { name: "Berta Has no job yet" }).waitFor();
  await later.page.getByRole("link", { name: "Ole Retired" }).waitFor();
  await later.page.getByRole("button", { name: /^Send to / }).waitFor();
  await later.sound("all");
  assert.deepEqual(later.errors, []);
  await later.context.close();
}
/** A fresh chat is one box to say what one wants; behind its quiet button the first meeting asks what the Heinzel is
 * there for, in the person's words, and hz keeps them. */
async function meet(options) {
  const hz = workspace();
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "meet", hz });
  const box = page.getByRole("textbox", { name: "What should Helmi do for you?" });
  await box.waitFor();
  await sound("box");
  await press(page.getByRole("button", { name: "Choose a name and a look first" }));
  const role = page.getByRole("textbox", { name: "What is it there for?" });
  await role.waitFor();
  assert.equal(await box.count(), 0, "one question at a time");
  const list = page.getByRole("list", { name: "Suggestions" });
  assert.equal(await list.getByRole("button").count(), 3);
  await press(list.getByRole("button").first());
  assert.equal(await role.inputValue(), await list.getByRole("button").first().textContent());
  await role.fill("Look after my blog, so that I can write.");
  await sound("role", list);
  await press(page.getByRole("button", { name: "Start", exact: true }));
  await page.waitForFunction((id) => document.documentElement.dataset.made === id, pip);
  assert.equal(hz.now.role, "Look after my blog, so that I can write.");
  assert.deepEqual(errors, []);
  await context.close();
}

/** What changed stands under "Done" and below the answer; one press takes it back, and what goes with it is named first. */
async function undo(options) {
  const later = changed("9", { at: at(-0.5), line: `“${blog.title}”: runs every day at 09:00`, turn_id: "t2" });
  const first = changed("5", {
    undo: {
      also: [{ change_id: later.change_id, line: later.line }],
      result: [{ what: "when", was: "every day at 09:00", now: "every day at 00:25 and 07:25" }],
    },
  });
  const both = [later, first];
  const said = "Done: your blog is looked after at 06:30 now, without the newsletters. ".repeat(12);
  const messages = [
    { id: "m1", seq: 1, role: "user", text: "Make it 06:30", status: "completed", at: at(-1) },
    { id: "m2", seq: 2, role: "assistant", text: said, status: "completed", turn_id: "t1", at: at(-1), changed: true },
  ];
  const jobs = [{ job: blog, state: "on", next_run: nextFull(24), last_run: null }];
  const hz = workspace({ jobs, messages });
  hz.now.changes = both;
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "undo", hz });
  const list = page.getByRole("region", { name: "Changes", exact: true });
  await press(page.getByRole("tab", { name: "Done" }));
  await press(page.getByRole("button", { name: /^History: changed 2 times, last / }));
  await list.getByText("You want to read it before the train leaves.").first().waitFor();
  await press(list.getByText("Before and after").last());
  await sound("changes", list);
  await press(list.getByRole("button", { name: /^Undo: .* 06:30/ }));
  const question = page.locator("dialog[open]");
  await says(question, ["Undo this too?", "09:00", "Then it is like this:", "every day at 00:25 and 07:25"]);
  await sound("goes-too", question);
  await press(question.getByRole("button", { name: "Undo all of it" }));
  await list.getByText("You took a change back", { exact: false }).waitFor();
  assert.equal(await list.getByText("Undone", { exact: true }).count(), 2);
  assert.deepEqual(errors, []);
  await context.close();

  hz.now.changes = [changed("5")];
  const talk = await opened(options.browser, { ...options, view: "chat", name: "undo-chat", hz });
  const back = talk.page.getByRole("button", { name: /^Undo: .* 06:30/ });
  await back.waitFor();
  // It stands whole above the message box, without a hand on the page.
  const [button, box] = [await back.boundingBox(), await talk.page.locator("textarea").last().boundingBox()];
  assert.ok(button.y + button.height <= box.y, `Undo ends at ${button.y + button.height}, the box begins at ${box.y}`);
  await talk.sound("below-the-answer", back);
  await talk.press(back);
  await talk.page.getByText("Undone", { exact: true }).waitFor();
  assert.deepEqual(talk.errors, []);
  await talk.context.close();
}

/** Each width and each engine sees light and dark once; for pictures, or for one alone, all of them. */
const modes = (engine, width) =>
  pictures || only ? ["light", "dark"] : [(engine === "chromium") === (width === 390) ? "light" : "dark"];

const WALKS = [
  first,
  created,
  otherAi,
  report,
  reports,
  day,
  held,
  watch,
  folder,
  ranOn,
  place,
  today,
  change,
  fixed,
  other,
  role,
  undo,
  chat,
  meet,
];

/** Every width and mode of one engine; the first fault ends it. */
async function inEngine(engine, launcher) {
  const outcomes = [];
  const widths = [390, 1280].filter((width) => !only || only === `${engine}-${width}`);
  if (widths.length === 0) return outcomes;
  const browser = await launcher.launch();
  try {
    for (const width of widths)
      for (const mode of modes(engine, width)) {
        const options = { browser, engine, width, mode };
        try {
          for (const walk of WALKS) if (!walked || walk.name === walked) await walk(options);
        } catch (error) {
          // Told first, for a page that hangs does not answer what stands on it.
          note(`${engine} ${width} ${mode} failed: ${error.stack}`);
          // What stood on the screen says more than the line that waited.
          const page = browser.contexts().at(-1)?.pages().at(-1);
          const stood = await page?.evaluate(
            () => (document.querySelector("dialog[open]") ?? document.body).textContent,
          );
          console.error(`${engine} ${width} ${mode} stood at: ${stood}`);
          if (pictures) await page?.screenshot({ path: `${pictures}/failed-${engine}-${width}-${mode}.png` });
          throw error;
        }
        outcomes.push({ browser: engine, width, mode });
      }
  } finally {
    note(`${engine}: closes`);
    await browser.close();
  }
  return outcomes;
}

const { base, close } = await builtPage("heinzel-jobs");
note("the page is built");
try {
  // Side by side: a walk mostly waits for its page, and each engine has a browser, pages and answers of its own.
  const ended = await Promise.allSettled([inEngine("chromium", chromium), inEngine("webkit", webkit)]);
  const fault = ended.find((one) => one.status === "rejected");
  if (fault) throw fault.reason;
  console.log(JSON.stringify(ended.flatMap((one) => one.value)));
} finally {
  await close();
}
