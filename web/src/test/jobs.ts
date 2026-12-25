// Made-up jobs for the tests and the browser fixture: Pip looks after a blog. Nothing here is a real person's.
import type { HeinzelAsk, HeinzelJob, HeinzelJobs, JobCommand, JobRun, JobView } from "@/heinzel/jobs/types";

export const pip = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";

export const command = (says: string, argv: string[], more: Partial<JobCommand> = {}): JobCommand => ({
  says,
  argv,
  reading: "",
  timeout_seconds: 60,
  codes: [0],
  keep: [],
  ...more,
});

export const blogCommands: JobCommand[] = [
  command("Whether the page answers", ["curl", "--silent", "--head", "https://blog.example/"], {
    reading: "HTTP/2 200 is good. Anything else is not.",
  }),
  command("What was written since yesterday", ["git", "log", "--oneline", "--since", "{yesterday}"]),
  command("Links that lead nowhere", ["sh", "bin/check-links", "--json"], {
    codes: [0, 1],
    keep: ["broken", "checked"],
  }),
];

export const job = (more: Partial<HeinzelJob> = {}): HeinzelJob => ({
  job_id: "job-blog-0001",
  title: "Look after the blog",
  task: "Look whether the blog is well: the page answers, no link is dead, and the last text went out. Say what needs me.",
  when: { times: ["00:25", "07:25"], days: [], every_minutes: null },
  may: [{ kind: "commands", folder: "/Users/ada/blog", commands: blogCommands }],
  tell: "needs-you",
  minutes: 5,
  ...more,
});

/** A private life: no command, no folder, no program. */
export const morning = (more: Partial<HeinzelJob> = {}): HeinzelJob =>
  job({
    job_id: "job-morning-0001",
    title: "Prepare my day",
    task: "Look at my calendar. Tell me what today brings, and remind me of one thing.",
    when: { times: ["07:00"], days: ["mon", "tue", "wed", "thu", "fri"], every_minutes: null },
    may: [{ kind: "read", data: "calendar" }],
    ...more,
  });

/** Leading a team at work. */
export const talks = (more: Partial<HeinzelJob> = {}): HeinzelJob =>
  job({
    job_id: "job-talks-0001",
    title: "Get my one-to-ones ready",
    task: "Look at what changed in the work items and at my calendar. Write me one question for each one-to-one.",
    when: { times: ["08:00"], days: ["mon"], every_minutes: null },
    may: [
      { kind: "read", data: "work-items" },
      { kind: "read", data: "calendar" },
    ],
    ...more,
  });

export const ask = (more: Partial<HeinzelAsk> = {}): HeinzelAsk => ({
  ask_id: "ask-blog-0001",
  session_id: pip,
  by: "heinzel",
  why: "You asked me twice this week whether the blog is up. I can look before you wake up.",
  job: job(),
  heinzel: null,
  move: null,
  takes_over: null,
  digest: "a".repeat(64),
  asked_at: "2026-03-04T19:00:00Z",
  state: "open",
  answered_at: null,
  approved: null,
  ...more,
});

/** The first Heinzel anybody asks for: it tells the time, once an hour, and needs nothing. */
export const kuno: NonNullable<HeinzelAsk["heinzel"]> = {
  name: "Kuno",
  role: "Tells you the time, once an hour.",
  appearance: { age: "old", beard: "long", hat: "ochre", shirt: "blue", build: "round", accessories: [] },
  jobs: [
    job({
      job_id: "job-time-0001",
      title: "Tell the time",
      task: "Send me a notification with the current time.",
      when: { times: [], days: [], every_minutes: 60 },
      may: [],
      tell: "every-time",
    }),
  ],
};

/** One for a private life: she reads, she writes, and says so once a day. */
export const helga: NonNullable<HeinzelAsk["heinzel"]> = {
  name: "Helga",
  role: "Reads your mail and your calendars and writes you a short brief for the day.",
  appearance: { age: "grown", beard: "none", hat: "green", shirt: "rose", build: "regular", accessories: ["scarf"] },
  jobs: [
    morning({
      title: "Morning brief",
      task: "Look at my mail and my calendars. Say what is on today, which mails need an answer and what to watch out for.",
      when: { times: ["07:00"], days: [], every_minutes: null },
      may: [
        { kind: "read", data: "mail" },
        { kind: "read", data: "calendar" },
      ],
      tell: "never",
      today: true,
    }),
  ],
};

export const run = (more: Partial<JobRun> = {}): JobRun => ({
  run_id: "run-blog-0001",
  job_id: "job-blog-0001",
  meant_for: "2026-03-04T06:25:00Z",
  started_at: "2026-03-04T06:25:04Z",
  seconds: 38,
  outcome: "done",
  reason: "",
  report: "The blog is well. The page answers, and all 212 links work.\n\nThe last text went out yesterday evening.",
  answers: [],
  ...more,
});

export const view = (more: Partial<JobView> = {}): JobView => ({
  job: job(),
  state: "on",
  problem: "",
  next_run: "2026-03-04T23:25:00Z",
  last_run: run(),
  open_ask: null,
  ...more,
});

export const heinzelJobs = (more: Partial<HeinzelJobs> = {}): HeinzelJobs => ({
  session_id: pip,
  role: "Pip looks after my blog and tells me when something needs me.",
  jobs: [],
  asks: [],
  service: true,
  zone: "Europe/Berlin",
  home: "/Users/ada",
  together_minutes: 30,
  readable: ["work-items", "calendar"],
  ...more,
});
