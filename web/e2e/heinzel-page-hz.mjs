// A made-up hz for the page of one Heinzel: what each of its states answers, and what a press changes. Nothing here is a
// real person's.
import { RULES, taskRule } from "./heinzel-page-rules.mjs";
import { netAnswers } from "./net-answers.mjs";

export const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const fritz = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const at = (hours) => new Date(Date.now() + hours * 3_600_000).toISOString();
/** `time` in Berlin's winter, `days` from today. */
const on = (days, time) => {
  const [hour, minute] = time.split(":").map(Number);
  const day = new Date(Date.now() + 3_600_000);
  return new Date(
    Date.UTC(day.getUTCFullYear(), day.getUTCMonth(), day.getUTCDate() + days, hour - 1, minute),
  ).toISOString();
};
/** What a skill says of its only version: Helmi wrote it nine days ago, after its person had said so in the chat. */
const firstVersion = (name) => {
  const by = { heinzel: helmi, name, turn: "", through: [] };
  const said = { why: "You showed me how", how: "own", yes: false, session: helmi, cursor: "m1", yours: true };
  const made = { number: 1, by, at: on(-9, "09:00"), what: "made", undoes: null, after_reading: false, ...said };
  return { by, at: made.at, made, now: made };
};
/** Days until the next Sunday (0) to Saturday (6), at least one. */
const until = (weekday) => ((weekday - new Date(Date.now() + 3_600_000).getUTCDay() + 6) % 7) + 1;
const clock = (time, ...days) => ({ times: [time], days, every_minutes: null, first: null, last: null });
const job = (id, title, task, when, more = {}) => ({
  job_id: `job-${id}`,
  title,
  task,
  when,
  tell: "every-time",
  with_sound: false,
  today: false,
  thinking: null,
  ...more,
});
const run = (id, report, more = {}) => ({
  run_id: `run-${id}`,
  job_id: `job-${id}`,
  meant_for: on(-1, "09:00"),
  started_at: on(-1, "09:00"),
  seconds: 31,
  outcome: "done",
  reason: "",
  report,
  limit: null,
  unread: [],
  ...more,
});
const past = (days, time) => ({ meant_for: on(days, time), started_at: on(days, time) });
const view = (one, next_run, last_run = null, state = "on") => ({ job: one, saved: 0, state, next_run, last_run });
const reads = (...kinds) => ({ may: kinds.map((data) => ({ kind: "read", data })) });

export const day = job(
  "day",
  "What is on today",
  "Look at my calendar. Tell me in a few lines what is on today, and one thing I should not forget.",
  clock("09:00"),
  { today: true },
);
const dinners = job(
  "dinners",
  "Dinners for the week",
  "Suggest seven simple dinners for the coming week, and write me one list of what to buy.",
  clock("18:00", "sun"),
);
const choir = job(
  "choir",
  "News from the choir",
  "Look whether the choir has written about the next concert. Tell me only if something changed.",
  clock("12:00", "mon", "thu"),
  { tell: "needs-you" },
);
const REPORT =
  "Two things today: the dentist at 11:00, and dinner with Ada at 19:00.\n\nDon't forget the insurance card.";
const three = [
  view(day, on(1, "09:00"), run("day", REPORT)),
  view(
    dinners,
    on(until(0), "18:00"),
    run("dinners", "Seven dinners, and 14 things to buy.", past(until(0) - 7, "18:00")),
  ),
  view(choir, null, run("choir", "Nothing new.", past(until(4) - 7, "12:00")), "paused"),
];
/** What hz records when somebody sets something up: `days` ago, by the person. */
const setUp = (number, { job_id, title }, days) => ({
  change_id: `change-${number}`,
  at: on(-days, "10:20"),
  by: "person",
  asked: false,
  after_reading: false,
  why: "",
  turn_id: null,
  kind: "made",
  job_id,
  title,
  line: `New: “${title}”`,
  parts: [],
  undoes: [],
  undone: false,
  undo: { also: [], result: [] },
  no_undo: "",
});
const LOOK = { age: "grown", build: "regular", beard: null, hat: null, shirt: null, accessories: [] };
const question = {
  ask_id: "ask-1",
  session_id: helmi,
  by: "heinzel",
  why: "You asked me what is on today. For that I have to look at your calendar.",
  access: reads("calendar"),
  heinzel: null,
  digest: "a".repeat(64),
  asked_at: at(-1),
  state: "open",
  has: reads(),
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
};
export const NO_AI = "Claude isn't signed in, so your Heinzels can't answer.";

/** What it has at work on this computer, for `minutes` now. */
const runs = (id, name, minutes) => ({
  id: `c-${id}`,
  session_id: helmi,
  heinzel: "Helmi",
  kind: "command",
  name,
  command: "find . -name '*.md' -print0 | xargs -0 wc -w | sort -n",
  folder: "Files",
  state: "running",
  background: true,
  network: false,
  started: at(-minutes / 60),
  until: at(1),
  ended: null,
  words: "",
  last: "",
});

/** The page it keeps about itself, in its parts; empty before it has written something. */
const mindPage = (mind) => ({
  row: { mark: { private: [], strangers: false } },
  sections: [
    { heading: "What I am here for", text: "My day.", by_hz: true },
    ...Object.entries(mind ?? {}).map(([heading, text]) => ({ heading, text, by_hz: false })),
  ],
  links_to: [],
});

/** What it goes by: hz's rules and what it is there for; nobody gave it a folder. */
const goesByRow = (kind, more) => ({
  ...{ kind, name: "", folder: "", folder_name: "", path: "", named_in: "", letters: 0, number: null, at: null },
  ...{ by: "unknown", by_name: "", state: "none", outside: false, why: "", same_as: "" },
  ...{ goes_on: false, last: "unknown", changed: false, ref: null, digest: "" },
  ...more,
});
const goesBy = () => ({
  ...{ session_id: helmi, turn_id: null, recorded: false, folders: 0, whole: true, closed: [] },
  rows: [
    goesByRow("profile", { letters: 310, at: at(-50), by: "you", state: "on", ref: "profile" }),
    goesByRow("rules", { by: "hz", state: "on", ref: "rules" }),
    goesByRow("role", { letters: 60, at: at(-3), by: "you", state: "on", ref: "role" }),
    goesByRow("learned", { number: 4, letters: 400, at: at(-12), by: "hz", state: "on", ref: "note:learned" }),
    goesByRow("skills", { number: 0 }),
  ],
});

/** An entry of its own schedule; what every Heinzel does at night is `standing`. */
const wakes = (id, line, next, standing) => ({
  entry_id: id,
  line,
  prompt: standing ? "" : "Remind them of the plan.",
  state: "on",
  next_at: next,
  done: 0,
  by_person: false,
  after_reading: false,
  standing,
});

const garden = "Sagt dir, ob der Garten dich braucht";
const frost = job("frost", "Warn me about frost", "Tell me to bring the plants in, and at which place it freezes.", {
  ...{ times: [], days: [], every_minutes: null, first: null, last: null, rule: RULES.frost },
  aside: { schedule: { times: ["07:00"] }, rule: null },
});
/** A page it had read wants it to wake itself by a rule: the card has the rule, and no values yet. */
const wake = {
  ...{ entry_id: "own-garden", prompt: "Look which bed is dry.", tell: "needs-you", rule: RULES.frost, today: null },
  line: `Looks after the beds, ${RULES.frost.said.en}`,
};

/** The states a person can meet: a new one, one at work, one with something running, one that asks, one whose AI doesn't answer, a retired one. */
export const STATES = {
  new: {},
  three: {
    jobs: three,
    role: "My day, the kitchen and the choir.",
    access: reads("calendar"),
    changes: [setUp(3, choir, 9), setUp(2, dinners, 12), setUp(1, day, 14)],
  },
  // Asked for in the chat: it is no job, and stands in the same list all the same.
  reminder: {
    own: [
      wakes("own-hz-dream", "Thinks back on its day and tidies its notes, every day at 03:11", on(1, "03:11"), true),
      wakes(
        "own-plan",
        "Reminds you to send the choir the plan for Thursday, Wed at 18:00",
        on(until(3), "18:00"),
        false,
      ),
    ],
  },
  // One task on a trigger with a schedule to go back to, one that has none, and a question about a third.
  rules: {
    jobs: [view(frost, null, run("frost", "Bring in the lemon tree: 2 degrees below zero at home."))],
    own: [
      {
        ...wakes("own-garden", `${garden}, ${RULES.deep.said.en}`, null, false),
        ...{ rule: RULES.deep, can_switch: false, with_sound: false },
      },
    ],
    asks: [{ ...question, access: null, why: "", after_reading: true, wake }],
    role: "The garden.",
  },
  runs: {
    jobs: three.slice(0, 1),
    role: "My day.",
    access: reads("calendar"),
    running: [runs("count", "Count the words in all notes", 3), runs("clean", "Clean up the shopping list", 0)],
  },
  life: {
    jobs: three.slice(0, 1),
    role: "My day.",
    access: reads("calendar"),
    home: { computer: "Mac mini", kind: "", town: null, since: "2025-11-03T09:00:00Z" },
    life: {
      made_at: "2025-11-03T09:00:00Z",
      made_by: null,
      entries: [
        { first: "2025-11-03", last: null, text: "Born", kind: "born", source: "hz's record 1", cursor: null },
        {
          first: "2025-12-01",
          last: "2025-12-31",
          text: "Told you what was on, 22 times",
          kind: "month",
          source: "p40",
          cursor: null,
        },
        {
          first: "2026-01-05",
          last: null,
          text: "First job of its own: the bins",
          kind: "turn",
          source: "p52",
          cursor: "c52",
        },
      ],
    },
  },
  mind: {
    jobs: three.slice(0, 1),
    role: "My day.",
    access: reads("calendar"),
    skills: [
      ["Bread", "Bake a loaf of bread."],
      ["Garden", "Look after the garden."],
      ["Guests", "Get ready for guests."],
    ],
    alerts: [
      {
        right_id: "right-1",
        key: "mail:school",
        what: "Mail from the school",
        at_night: true,
        since: "2026-12-12T10:20:00+01:00",
      },
    ],
    mind: {
      "What I know about you": "You like short answers.\n\n- Tea, not coffee\n- No meetings before nine",
      "What I learned": "The bins go out on Tuesday evening.",
      "Who I work with": "",
    },
  },
  // Before its question is answered it can have told nothing of a calendar.
  asks: { jobs: [{ ...three[0], last_run: null }], role: "My day.", asks: [question], changes: [setUp(1, day, 0)] },
  broken: { jobs: three.slice(0, 2), role: "My day and the kitchen.", access: reads("calendar"), problem: NO_AI },
  retired: { jobs: three, role: "My day, the kitchen and the choir.", state: "retired" },
};

export function madeUpHz(state) {
  const { problem = null, ...first } = STATES[state];
  const now = {
    id: helmi,
    jobs: [],
    asks: [],
    changes: [],
    running: [],
    alerts: [],
    skills: [],
    own: [],
    mind: null,
    life: { made_at: null, made_by: null, entries: [] },
    home: { computer: "", kind: "", town: null, since: null },
    role: "",
    access: reads(),
    state: "awake",
    name: "Helmi",
    look: LOOK,
    revision: 1,
    ...first,
  };
  Object.assign(now, structuredClone(now)); // each walk changes its own copy
  /** The one a request is about: this one, or the one that was made meanwhile. */
  const all = [now];
  const whose = (body, query) =>
    all.find(({ id }) => id === (body?.session_id ?? query?.get("session_id") ?? helmi)) ?? now;
  const presses = [];
  const jobs = (now) => ({
    session_id: now.id,
    role: now.role,
    jobs: now.jobs,
    access: now.access,
    asks: now.asks,
    problem,
    limit: { usd: 1, used_usd: 0.05, counted_usd: 0.05, until: null, went_on: 0, unpriced: false },
    service: true,
    zone: "Europe/Berlin",
    home: "/Users/ada",
    readable: ["calendar", "mail"],
    sources: [{ data: "calendar", provider: "larch-days", others: [], problem: "" }],
  });
  const changes = ({ id, changes: list }) => ({ session_id: id, changes: list, more: false });
  const session = (now) => ({
    session_id: now.id,
    heinzel_id: now.id,
    kind: "heinzel",
    name: now.name,
    appearance: now.look,
    profile_revision: now.revision,
    contract_version: null,
    state: now.state,
    last_seq: now.revision, // each change is one more entry in its record
    messages: [],
    pending_actions: [],
    questions: [],
    contracts: [],
    attachments: [],
    costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2, unknown_turns: 0 },
    schedule: null,
    has_more: false,
  });
  const none = () => ({ session_id: helmi, items: [], next_cursor: null });
  const spent = (key, name, cost_usd, runs) => ({ key, name, cost_usd, covered_usd: cost_usd, runs, unpriced: 0 });
  const answers = {
    "/api/heinzel/session": (body, query) => session(whose(body, query)),
    "/api/heinzel/sessions": () => ({
      sessions: all.map(({ id, name, look, state: stands, asks, revision }) => ({
        session_id: id,
        name,
        appearance: look,
        state: stands,
        last_seq: revision,
        updated_at: at(-1),
        waiting_count: asks.length,
        runs_last_hour: 0,
        queued_runs: 0,
        last_run_failed: false,
        last_approved_at: null,
        activity: asks.length ? "waiting_for_you" : "idle",
      })),
    }),
    "/api/heinzel/profile": ({ name, appearance, parts }) => {
      const said = (part) => !parts || parts.includes(part);
      const worn = Object.entries(appearance).filter(([part]) => said(part));
      const look = { ...now.look, ...Object.fromEntries(worn) };
      Object.assign(now, { name: said("name") ? name : now.name, look, revision: now.revision + 1 });
      return session(now);
    },
    "/api/heinzel/new-chat": ({ name, appearance }) => {
      const made = {
        id: fritz,
        jobs: [],
        asks: [],
        changes: [],
        role: "",
        access: reads(),
        state: "awake",
        revision: 1,
      };
      all.push({ ...made, name, look: appearance });
      return session(all.at(-1));
    },
    "/api/heinzel/restore": () => {
      now.state = "awake";
      return session(now);
    },
    "/api/heinzel/retire": () => {
      now.state = "retired";
      return session(now);
    },
    "/api/heinzel/level": (body, query) => ({
      session_id: whose(body, query).id,
      profile_revision: now.revision,
      level: "auto",
      provider: null,
      model: null,
      problem,
      limit: null,
      runs_as: problem ? null : { model: "claude-sonnet", level: { asked: "auto", ran: "medium", source: "exact" } },
    }),
    "/api/ai/access/list": () => ({
      selected: "claude-code",
      options: [
        {
          name: "claude-code",
          title: "Claude Code",
          heinzels: true,
          status: problem ? "not signed in" : "ready",
          models: [],
        },
        { name: "chatgpt", title: "ChatGPT plan", heinzels: true, status: "ready", models: [] },
        { name: "dummy", title: "Dummy (always answers 42)", heinzels: true, status: "ready", models: [] },
      ],
    }),
    "/api/ai/models": () => ({ access: "claude-code", title: "Claude Code", billing: "plan", models: [], efforts: [] }),
    "/api/ai/usage": () => ({
      breakdowns: {
        heinzel: now.jobs.length ? [spent(helmi, now.name, 0.9, 31)] : [],
        job: now.jobs.map(({ job: one }, place) => spent(`${helmi}/${one.job_id}`, one.title, place ? 0.11 : 0.52, 12)),
      },
    }),
    "/api/org/calendars": () => ({ provider: "larch-days", read: ["Ada", "Family"], switched_off: [], problem: null }),
    "/api/heinzel/skills": () => ({
      ...{ folder: "/made-up/Skills", problems: [], learns: "on" },
      skills: now.skills.map(([title, description], at) => ({
        ...{ name: title.toLowerCase(), title, description, state: "on", workspace: "", comes_with: "", source: "" },
        ...{
          after_reading: false,
          version: 1,
          files: [],
          needs: [],
          times: 1,
          well: 1,
          wrong: 0,
          last: null,
          goes: null,
        },
        ...firstVersion(now.name),
        users: at
          ? []
          : [
              {
                heinzel: helmi,
                name: now.name,
                off: false,
                last: on(-1, "17:21"),
                times: 1,
                jobs: [],
                well: 1,
                wrong: 0,
              },
            ],
      })),
    }),
    "/api/heinzel/end-alert-right": ({ session_id, right_id }) => {
      now.alerts = now.alerts.filter((one) => one.right_id !== right_id);
      return { session_id, rights: now.alerts };
    },
    "/api/heinzel/alert-rights": (body, query) => ({
      session_id: whose(body, query).id,
      rights: whose(body, query).alerts,
    }),
    "/api/heinzel/data-rights": (body, query) => ({
      session_id: whose(body, query).id,
      ai: "Claude",
      allowed: [],
      questions: [],
      missed: [],
      kept_in: null,
    }),
    "/api/heinzel/jobs": (body, query) => jobs(whose(body, query)),
    "/api/heinzel/job-runs": (_, query) =>
      now.jobs.flatMap(({ job: { job_id }, last_run }) =>
        job_id === query.get("job_id") && last_run ? [last_run] : [],
      ),
    "/api/heinzel/set-role": ({ role }) => {
      now.role = role;
      return jobs(now);
    },
    "/api/heinzel/save-job": ({ session_id, job_id, at: times = [], days = [], every_minutes = null, ...words }) => {
      const now = whose({ session_id });
      const id = job_id || `job-new-${now.jobs.length}`;
      const one = {
        ...words,
        job_id: id,
        title: words.title || words.task.slice(0, 40),
        when: { times, days, every_minutes, first: null, last: null },
      };
      const before = now.jobs.find((each) => each.job.job_id === id);
      const next = {
        ...view(one, on(1, times[0] ?? "08:00"), before?.last_run ?? null),
        saved: (before?.saved ?? 0) + 1,
      };
      now.jobs = before ? now.jobs.map((each) => (each === before ? next : each)) : [...now.jobs, next];
      if (!before) now.changes = [setUp(now.changes.length + 1, one, 0), ...now.changes];
      return jobs(now);
    },
    "/api/heinzel/ask-access": ({ session_id, access }) => {
      const now = whose({ session_id });
      now.asks = [{ ...question, session_id, by: "person", why: "", access }];
      return now.asks[0];
    },
    "/api/heinzel/undo-change": ({ session_id, change_id }) => {
      const now = whose({ session_id });
      const { job_id } = now.changes.find((one) => one.change_id === change_id);
      now.jobs = now.jobs.filter(({ job: one }) => one.job_id !== job_id);
      now.changes = now.changes.map((one) =>
        one.change_id === change_id ? { ...one, undone: true, undo: null } : one,
      );
      return changes(now);
    },
    "/api/heinzel/pause-job": ({ job_id }) => {
      now.jobs = now.jobs.map((one) => (one.job.job_id === job_id ? { ...one, state: "paused", next_run: null } : one));
      return jobs(now);
    },
    "/api/heinzel/resume-job": ({ job_id }) => {
      now.jobs = now.jobs.map((one) =>
        one.job.job_id === job_id ? { ...one, state: "on", next_run: on(1, "09:00") } : one,
      );
      return jobs(now);
    },
    "/api/heinzel/answer-ask": ({ yes }) => {
      if (yes) now.access = now.asks[0].access;
      now.asks = [];
      return jobs(now);
    },
    "/api/heinzel/list": () => ({ heinzelmaennchen: [], next: [] }),
    "/api/heinzel/home": () => now.home,
    "/api/heinzel/own-schedule": (body, query) => ({
      session_id: whose(body, query).id,
      entries: whose(body, query) === now ? now.own : [],
      today: 0,
      a_day: 48,
      last_run: "",
      works: false,
    }),
    "/api/heinzel/task-rule": (_, query) =>
      query.get("task_id") === "job-frost"
        ? taskRule(helmi, "job-frost", frost.title, "frost")
        : taskRule(helmi, "own-garden", garden, "deep"),
    "/api/heinzel/task-runs-on": ({ session_id, task_id, side }) => {
      now.jobs = now.jobs.map((one) => {
        const { rule, aside, ...times } = one.job.when;
        const when =
          side === "schedule"
            ? { ...times, ...aside.schedule, aside: { rule, schedule: null } }
            : { ...times, times: [], rule: aside.rule, aside: { rule: null, schedule: { times: times.times } } };
        return one.job.job_id === task_id
          ? { ...one, job: { ...one.job, when }, next_run: side === "schedule" ? on(1, "07:00") : null }
          : one;
      });
      return { session_id, task_id, runs_on: side, says: "" };
    },
    "/api/heinzel/run-own-entry-now": ({ entry_id }) => ({
      ...run("garden", "Nothing in the garden needs you."),
      job_id: entry_id,
    }),
    "/api/heinzel/life": () => ({ session_id: helmi, ...now.life }),
    "/api/heinzel/goes-by": goesBy,
    "/api/heinzel/chat-tools": (body, query) => ({ session_id: whose(body, query).id, places: [] }),
    "/api/heinzel/chat-model": () => {
      const effort = { effort: "medium", title: "Medium" };
      const runs = { model: "claude-sonnet", title: "Claude Sonnet", effort: "medium", effort_title: "Medium" };
      return {
        ...{ session_id: null, provider: "anthropic", company: "Anthropic", problem: null, limit: null },
        ...{ chosen: null, next: runs, usual: runs },
        models: [{ model: runs.model, title: runs.title, efforts: [effort], usual_effort: "medium" }],
      };
    },
    "/api/heinzel/note": () => mindPage(now.mind),
    "/api/heinzel/note-section-save": ({ heading, text }) => {
      now.mind[heading] = text;
      return mindPage(now.mind);
    },
    "/api/heinzel/commands": () => ({ able: true, why: "", running: now.running, ended: [] }),
    "/api/heinzel/command-stop": ({ command }) => {
      now.running = now.running.filter(({ id }) => id !== command);
      return { able: true, why: "", running: now.running, ended: [] };
    },
    "/api/heinzel/chat-context": (body, query) => ({
      session_id: whose(body, query).id,
      model: "claude-sonnet",
      limit: 200_000,
      used: 8_640,
      measured: true,
      counted: 8_640,
      counted_at: at(-1),
      answering: false,
      parts: [],
      can_sum_up: false,
      questions_left: null,
      cached_until: null,
      next_billing: "plan",
      next_usd: null,
      next_usd_cold: null,
      on_demand: 0,
      talk: 0,
      talk_room: 160_000,
      lengths: [],
      summed_up: 0,
      summed_up_at: null,
      sums_up_at: null,
      waiting: [],
      waiting_more: 0,
    }),
    "/api/heinzel/coming": () => {
      const row = (day, time, end, title, more) => {
        const first = on(day, time);
        return {
          ...{ session_id: helmi, name: now.name, kind: "job", id: "job-day", title, day: first.slice(0, 10), first },
          ...{ last: on(day, end), times: 1, state: "on", standing: false, ...more },
        };
      };
      return {
        ...{ zone: "Europe/Berlin", until: on(7, "23:59"), service: true },
        rows: [
          row(1, "09:00", "09:00", "What is on today", {}),
          row(1, "10:00", "20:00", "Look for mail from the school", { id: "job-mail", times: 11 }),
          row(1, "18:00", "18:00", "Reminds you to send the choir the plan", { kind: "own", id: "own-plan" }),
          row(2, "09:00", "09:00", "What is on today", {}),
          row(3, "18:00", "18:00", "Dinners for the week", { id: "job-dinners", state: "paused" }),
          row(3, "23:11", "23:11", "Thinks back on its day", { kind: "own", id: "own-hz-dream", standing: true }),
        ],
        watching: [
          {
            ...{ session_id: helmi, name: now.name, id: "own-rain", title: "Tells you to take in the washing" },
            ...{ when: "when it rains, from 08:00 to 22:00", paused: false },
          },
        ],
      };
    },
    ...netAnswers("one"),
    "/api/heinzel/heard": () => ({
      as_of: at(0),
      now: { time: "Saturday, 2026-12-26, 14:20 (Europe/Berlin)", outside: { weather: "snow", degrees: 1 } },
      heard: [],
    }),
    "/api/heinzel/done-files": () => ({ able: true, before: "", files: [], opened: null }),
    "/api/heinzel/done-work": () => ({ before: "", running: [], works: [], opened: null }),
    "/api/heinzel/done-calls": () => ({ before: "", answers: [], tools: [], looked_to: null, opened: null }),
    "/api/heinzel/changes": (body, query) => changes(whose(body, query)),
    "/api/heinzel/latest-scheduled-agent-proposal": () => null,
    "/api/heinzel/latest-profile-proposal": () => null,
    "/api/heinzel/personal-artifacts": () => ({ session_id: helmi, artifacts: [] }),
    "/api/heinzel/notification-proposals": none,
    "/api/heinzel/skill-drafts": none,
    "/api/heinzel/agent-schedules": none,
    "/api/heinzel/connected-read-options": () => [],
    "/api/heinzel/connected-read-state": () => ({ session_id: helmi, status: "none", proposal: null }),
    "/api/heinzel/connected-read-set-proposal": () => null,
    "/api/heinzel/latest-source-suggestion-view": () => null,
    "/api/heinzel/latest-source-set-suggestion-view": () => null,
    "/api/heinzel/latest-schedule-suggestion-view": () => null,
    "/api/heinzel/release-draft-activity": () => [],
    "/api/system/daemon/status": () => ({ installed: true, platform: "darwin", paused: false }),
    "/api/system/config/show": () => ({ settings: [] }),
    "/api/system/notify/push": () => ({ feature: true, on: false, kinds: {}, devices: [], detail: "", share: false }),
  };
  /** Answer every request of `page`; a press is kept with its words. */
  const serve = (page) =>
    page.route(
      (url) => url.pathname.startsWith("/api/"),
      async (route) => {
        const request = route.request();
        const url = new URL(request.url());
        const answer = answers[url.pathname];
        const body = request.method() === "POST" ? request.postDataJSON() : undefined;
        if (body) presses.push([url.pathname, body]);
        if (!answer) return route.fulfill({ status: 404, json: { error: `no answer for ${url.pathname}` } });
        return route.fulfill({ json: answer(body, url.searchParams) ?? null });
      },
    );
  return { serve, presses, now, answers };
}
