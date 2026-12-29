// Made-up jobs for the tests and the browser fixture: Pip looks after a blog. Nothing here is a real person's.
import type { HeinzelChange } from "@/heinzel/jobs/changes";
import type { JobRunsOn } from "@/heinzel/jobs/RunsOnLine";
import type {
  Access,
  CardDone,
  HeinzelAsk,
  HeinzelJob,
  HeinzelJobs,
  JobRun,
  JobView,
  May,
  NewHeinzel,
} from "@/heinzel/jobs/types";

export const pip = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";

export const reads = (...kinds: Extract<May, { kind: "read" }>["data"][]): Access => ({
  may: kinds.map((data) => ({ kind: "read", data, answers: false })),
});

/** The blog's own folder, or only a copy of it. */
export const inFolder = (rehearsal = false): Access => ({
  may: [{ kind: "folder", folder: "/Users/ada/blog", rehearsal }],
});

/** The town library: a place whose tools Pip may use. */
export const library = (more: Partial<Extract<May, { kind: "tools" }>> = {}): Extract<May, { kind: "tools" }> => ({
  kind: "tools",
  place: "mcp:library",
  changes: false,
  name: "Town library",
  looks: ["opening hours", "find book"],
  prepares: more.changes ? ["reserve book"] : [],
  stamp: "ab12",
  behind: "library-mcp",
  known: ["a1", "b2"],
  ...more,
});

export const job = (more: Partial<HeinzelJob> = {}): HeinzelJob => ({
  job_id: "job-blog-0001",
  title: "Look after the blog",
  task: "Look whether the blog is well: the page answers, no link is dead, and the last text went out. Say what needs me.",
  when: {
    times: ["00:25", "07:25"],
    days: [],
    every_minutes: null,
    first: null,
    last: null,
    but: null,
    of_month: null,
    not_after: null,
  },
  tell: "needs-you",
  today: false,
  with_sound: false,
  thinking: null,
  runs_on: null,
  skill: null,
  setup: null,
  ...more,
});

/** A private life. */
export const morning = (more: Partial<HeinzelJob> = {}): HeinzelJob =>
  job({
    job_id: "job-morning-0001",
    title: "Prepare my day",
    task: "Look at my calendar. Tell me what today brings, and remind me of one thing.",
    when: {
      times: ["07:00"],
      days: ["mon", "tue", "wed", "thu", "fri"],
      every_minutes: null,
      first: null,
      last: null,
      but: null,
      of_month: null,
      not_after: null,
    },
    ...more,
  });

/** Leading a team at work. */
export const talks = (more: Partial<HeinzelJob> = {}): HeinzelJob =>
  job({
    job_id: "job-talks-0001",
    title: "Get my one-to-ones ready",
    task: "Look at what changed in the issues and at my calendar. Write me one question for each one-to-one.",
    when: {
      times: ["08:00"],
      days: ["mon"],
      every_minutes: null,
      first: null,
      last: null,
      but: null,
      of_month: null,
      not_after: null,
    },
    ...more,
  });

/** A question about what Pip may use. */
export const ask = (more: Partial<HeinzelAsk> = {}): HeinzelAsk => ({
  ask_id: "ask-blog-0001",
  session_id: pip,
  by: "heinzel",
  why: "You asked me twice this week what stands in your calendar. I can look before you wake up.",
  access: reads("calendar"),
  skill: null,
  profile: null,
  heinzel: null,
  hears: null,
  wanted_by: null,
  servers: null,
  digest: "a".repeat(64),
  asked_at: "2026-03-04T19:00:00Z",
  state: "open",
  guessed: [],
  heard: null,
  has: reads(),
  job: null,
  day: null,
  talk: null,
  wake: null,
  was: null,
  role: null,
  was_role: "",
  other: null,
  look: null,
  touches: [],
  after_reading: false,
  problem: null,
  ...more,
});

/** What came of a card in Pip's chat: a yes about Pip itself, unless it says otherwise. */
export const cardDone = (more: Partial<CardDone> = {}): CardDone => ({
  ask_id: "ask-blog-0001",
  kind: "card",
  turn_id: "turn-1",
  at: "2026-03-04T19:01:00Z",
  yes: true,
  about: "other",
  session_id: pip,
  name: "Pip",
  look: null,
  did: "changed",
  says: "a blue hat",
  stands: "so",
  changes: [],
  ...more,
});

/** One change of a look, as hz lists it. */
export const lookChange = (more: Partial<HeinzelChange> = {}): HeinzelChange => ({
  change_id: "change-9",
  at: "2026-03-04T19:01:00Z",
  by: "person",
  asked: true,
  after_reading: false,
  why: "",
  turn_id: null,
  through: "",
  kind: "changed",
  job_id: null,
  entry_id: null,
  title: "",
  line: "A blue hat",
  parts: [{ what: "look", was: "a purple hat", now: "a blue hat" }],
  undoes: [],
  undone: false,
  undo: { also: [], result: [{ what: "look", was: "a blue hat", now: "a purple hat" }] },
  no_undo: "",
  ...more,
});

/** Pip suggests another Heinzel. */
export const suggest = (heinzel: NewHeinzel, more: Partial<HeinzelAsk> = {}): HeinzelAsk =>
  ask({ access: null, heinzel, why: "", ...more });

/** The parts of a look nobody has chosen. */
export const unsaid = { hat_kind: null, hair: null, hair_style: null, pattern: null, trousers: null, boots: null };

/** The first Heinzel anybody asks for: it tells the time, once an hour, and needs nothing. */
export const kuno: NewHeinzel = {
  name: "Kuno",
  role: "Tells you the time, once an hour.",
  appearance: { ...unsaid, age: "old", beard: "long", hat: "ochre", shirt: "blue", build: "round", accessories: [] },
  jobs: [
    job({
      job_id: "job-time-0001",
      title: "Tell the time",
      task: "Send me a notification with the current time.",
      when: {
        times: [],
        days: [],
        every_minutes: 60,
        first: null,
        last: null,
        but: null,
        of_month: null,
        not_after: null,
      },
      tell: "every-time",
    }),
  ],
  access: reads(),
};

/** One for a private life: she reads, she writes, and says so once a day. */
export const helga: NewHeinzel = {
  name: "Helga",
  role: "Reads your mail and your calendars and writes you a short brief for the day.",
  appearance: {
    ...unsaid,
    age: "grown",
    beard: "none",
    hat: "green",
    shirt: "rose",
    build: "regular",
    accessories: ["scarf"],
  },
  jobs: [
    morning({
      title: "Morning brief",
      task: "Look at my mail and my calendars. Say what is on today, which mails need an answer and what to watch out for.",
      when: {
        times: ["07:00"],
        days: [],
        every_minutes: null,
        first: null,
        last: null,
        but: null,
        of_month: null,
        not_after: null,
      },
      tell: "never",
      today: true,
    }),
  ],
  access: reads("mail", "calendar"),
};

export const run = (more: Partial<JobRun> = {}): JobRun => ({
  run_id: "run-blog-0001",
  job_id: "job-blog-0001",
  meant_for: "2026-03-04T06:25:00Z",
  started_at: "2026-03-04T06:25:04Z",
  seconds: 38,
  outcome: "done",
  read: [],
  unread: [],
  left: [],
  looked_at: null,
  looked_at_more: 0,
  reason: "",
  report: "The blog is well. The page answers, and all 212 links work.\n\nThe last text went out yesterday evening.",
  cost_usd: 0.03,
  limit: null,
  ran_on: { model: "claude-sonnet-5-6", title: "Sonnet 5.6", effort: "medium", effort_title: "Medium" },
  ...more,
});

/** What hz says a job runs on, by name. */
export const runsOn = (more: Partial<JobRunsOn> = {}): JobRunsOn => ({
  words: "Sonnet 5.6, medium",
  now: { model: "claude-sonnet-5-6", title: "Sonnet 5.6", effort: "medium", effort_title: "Medium" },
  chosen: "",
  why: "",
  instead: "",
  problem: null,
  ...more,
});

export const view = (more: Partial<JobView> = {}): JobView => ({
  job: job(),
  state: "on",
  saved: 7,
  paused_until: null,
  next_run: "2026-03-04T23:25:00Z",
  last_run: run(),
  runs_on: runsOn(),
  ...more,
});

export const heinzelJobs = (more: Partial<HeinzelJobs> = {}): HeinzelJobs => ({
  session_id: pip,
  role: "Pip looks after my blog and tells me when something needs me.",
  jobs: [],
  access: reads(),
  asks: [],
  done: [],
  problem: null,
  limit: { usd: 1, used_usd: 0.12, counted_usd: 0.12, until: null, went_on: 0, unpriced: false },
  service: true,
  zone: "Europe/Berlin",
  home: "/Users/ada",
  readable: ["work-items", "calendar"],
  folders: false,
  sources: [],
  ...more,
});
