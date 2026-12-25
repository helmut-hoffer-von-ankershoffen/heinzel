// A Heinzel gets a job on its page (ADR 0194), in the three cases it is made for: a private life without any command, a
// team at work, and a watch with commands. The form's four steps, the card in full, one press, a try, the report. The real page with local API fakes, in Chromium and WebKit on a phone
// (with taps) and a desk, light and dark, with axe on every state. HZ_JOBS_PICTURES: a folder for pictures; HZ_JOBS_ONLY:
// one engine and width, such as `chromium-390`; HZ_JOBS_WALK: one walk, such as `created`.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium, webkit } from "playwright-core";
import { scaled } from "./timing.mjs";
import { journeyServer } from "./vite-server.mjs";

const require = createRequire(import.meta.url);
const axe = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const pictures = process.env.HZ_JOBS_PICTURES;
const only = process.env.HZ_JOBS_ONLY;
const walked = process.env.HZ_JOBS_WALK;
if (pictures) mkdirSync(pictures, { recursive: true });
const pip = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const digest = (letter) => letter.repeat(64);

const command = (says, argv, more = {}) => ({
  says,
  argv,
  reading: "",
  timeout_seconds: 60,
  codes: [0],
  keep: [],
  ...more,
});
const blog = {
  job_id: "job-blog",
  title: "Look after the blog",
  task: "Look whether the blog is well: the page answers, no link is dead, and the last text went out. Tell me what needs me, and what you could not find out.",
  when: { times: ["00:25", "07:25"], days: [], every_minutes: null },
  may: [
    {
      kind: "commands",
      folder: "/Users/ada/blog",
      commands: [
        command("Whether the page answers", ["curl", "--silent", "--head", "https://blog.example/"], {
          reading: "HTTP/2 200 is good. Anything else is not.",
        }),
        command("What was written since yesterday", ["git", "log", "--oneline", "--since", "{yesterday}"]),
        command("Links that lead nowhere", ["sh", "bin/check-links", "--json"], {
          codes: [0, 1],
          keep: ["broken", "checked"],
          timeout_seconds: 600,
        }),
      ],
    },
  ],
  tell: "needs-you",
  minutes: 5,
};
const read = (...kinds) => kinds.map((data) => ({ kind: "read", data }));
const talks = {
  job_id: "job-talks",
  title: "Get my one-to-ones ready",
  task: "Look at what changed in the work items since last week and at my calendar. For each one-to-one of this week, write me what went well, what is stuck and one question to ask.",
  when: { times: ["08:00"], days: ["mon"], every_minutes: null },
  may: read("work-items", "calendar"),
  tell: "every-time",
  minutes: 5,
};
const meals = {
  job_id: "job-meals",
  title: "Plan the meals",
  task: "Look at my calendar for the evenings of the week. Write a meal for each one, quick where I come home late, and a list of what to buy.",
  when: { times: ["18:00"], days: ["sun"], every_minutes: null },
  may: read("calendar"),
  tell: "every-time",
  minutes: 5,
};
const more = {
  ...blog,
  when: { ...blog.when, times: ["06:00", "18:00"] },
  may: [
    {
      ...blog.may[0],
      commands: [
        ...blog.may[0].commands,
        command("How full the disk is", ["df", "-h", "/"]),
        command("Comments that wait for an answer", ["sh", "bin/comments", "--open", "--since", "{yesterday}"]),
      ],
    },
    { kind: "read", data: "calendar" },
  ],
};
const asked = (job, letter, rest = {}) => ({
  ask_id: `ask-${letter}`,
  session_id: pip,
  by: "person",
  why: "",
  job,
  heinzel: null,
  move: null,
  takes_over: null,
  digest: digest(letter),
  asked_at: "2026-03-04T19:00:00Z",
  state: "open",
  answered_at: null,
  approved: null,
  ...rest,
});
/** What a press for a finger is looked at in, when a state is looked at as a whole. */
const PARTS = /^(Jobs|Waiting for|Pip (wants|asks))/;
const at = (hours) => new Date(Date.now() + hours * 3_600_000).toISOString();
/** The next full hour of `every` hours, counted from 06:00 UTC, which is 07:00 in Berlin in winter. */
const nextFull = (every, more = 0, from = 6) => {
  const [step, shift] = [every * 3_600_000, from * 3_600_000];
  return new Date((Math.floor((Date.now() - shift) / step) + 1) * step + shift + more * 3_600_000).toISOString();
};
const seen = [
  {
    says: "Whether the page answers",
    command: "curl --silent --head https://blog.example/",
    outcome: "answered",
    exit_code: 0,
    seconds: 0.4,
    output: "HTTP/2 200\ncontent-type: text/html; charset=utf-8\n<img src=x onerror=alert(1)>\n",
    cut: false,
    note: "",
  },
  {
    says: "What was written since yesterday",
    command: "git log --oneline --since 2026-03-03",
    outcome: "timed-out",
    exit_code: null,
    seconds: 60,
    output: "",
    cut: false,
    note: "It gave no answer within 1 minute, so hz ended it. Not known.",
  },
  {
    says: "Links that lead nowhere",
    command: "links --json",
    outcome: "missing",
    exit_code: null,
    seconds: 0,
    output: "",
    cut: false,
    note: "There is no such program in the folder or on the search path. Not known.",
  },
];
const WATCHED =
  "## One thing needs you\n\nThe page answers. I could **not find out** whether links are dead: the program is not there.\n\n- Look at `links`.";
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
  answers: [],
  ...rest,
});

const NOT_YET = "hz can't do this yet; you can say no, or leave the question open";

/** hz as the page sees it: one Heinzel, its jobs, and what a press does. */
function workspace({
  jobs = [],
  asks = [],
  role = "",
  service = true,
  refuse = null,
  messages = [],
  watch = false,
  files = [],
  ai = "claude-code",
  widgets = [],
} = {}) {
  const none = () => ({ session_id: pip, items: [], next_cursor: null });
  const now = { watch, jobs, asks, role, service, runs: jobs.length ? [run("run-1")] : [] };
  const presses = [];
  const state = () => ({
    session_id: pip,
    role: now.role,
    jobs: now.jobs,
    asks: now.asks,
    service: now.service,
    zone: "Europe/Berlin",
    home: "/Users/ada",
    together_minutes: 30,
    readable: ["work-items", "calendar"],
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
      problem: null,
      runs_as: null,
    }),
    "/api/ai/access/list": () => ({
      selected: ai,
      options: [
        { name: "claude-code", title: "Claude Code", core_engine: false, plugin: null, models: [] },
        { name: "codex", title: "Codex", core_engine: false, plugin: null, models: [] },
      ],
    }),
    "/api/ai/models": () => ({ access: "claude-code", title: "Claude Code", billing: "plan", models: [], efforts: [] }),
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
    "/api/system/daemon/status": () => ({ installed: false, supported: true, paused: false }),
    "/api/system/ui/widgets": (_, query) => widgets.filter(({ id }) => id === (query.get("item") ?? id)),
    "/api/heinzel/jobs": (_, query) => (query.get("session_id") === born ? now.born : state()),
    "/api/heinzel/set-role": ({ role: said }) => {
      now.role = said;
      return state();
    },
    "/api/heinzel/ask-job": ({ job }) => {
      const real = job.may.map((may) =>
        may.kind === "commands" ? { ...may, folder: may.folder.replace(/^~/, "/Users/ada") } : may,
      );
      const ask = asked({ ...job, may: real }, "c");
      now.asks = [...now.asks.filter((open) => open.job?.job_id !== job.job_id), ask];
      return ask;
    },
    "/api/heinzel/answer-ask": (press) => {
      presses.push(press);
      const ask = now.asks.find((open) => open.ask_id === press.ask_id);
      if (press.yes && !ask.job && ask.heinzel.name === "Mo") return { status: 400, error: NOT_YET };
      if (refuse && press.digest === refuse.old) {
        now.asks = [refuse.next];
        return { status: 409, error: "This is not the text you saw; look at the question again before you answer" };
      }
      assert.equal(press.digest, ask.digest, "the press names the text that was shown");
      now.asks = now.asks.filter((open) => open !== ask);
      if (press.yes && ask.heinzel) {
        const [job] = ask.heinzel.jobs;
        const first = { ...run("run-first"), job_id: job.job_id, outcome: "running", seconds: null, report: "" };
        const next_run = nextFull(job.when.every_minutes ? 1 : 24);
        now.born = {
          ...state(),
          session_id: born,
          jobs: [{ job, state: "on", problem: "", next_run, last_run: first, open_ask: null }],
        };
        return { ...state(), created: born };
      }
      if (press.yes)
        now.jobs = [
          ...now.jobs.filter((view) => view.job.job_id !== ask.job.job_id),
          { job: ask.job, state: "on", problem: "", next_run: at(5), last_run: null, open_ask: null },
        ];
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
      now.reads = 0;
      return begun;
    },
    "/api/heinzel/pause-job": () => {
      now.jobs = now.jobs.map((view) => ({ ...view, state: "paused", next_run: null }));
      return state();
    },
    "/api/heinzel/resume-job": () => {
      now.jobs = now.jobs.map((view) => ({ ...view, state: "on", next_run: at(5) }));
      return state();
    },
    "/api/heinzel/remove-job": () => {
      now.jobs = [];
      return state();
    },
    "/api/heinzel/job-runs": () => now.runs,
    "/api/heinzel/job-run": (_, query) => ({
      ...now.runs.find((one) => one.run_id === query.get("run_id")),
      answers: now.watch ? seen : [],
    }),
  };
  /** The run that was tried is over: the next read finds its report. */
  const finish = () => {
    const over = { ...run("run-now"), meant_for: null, report: now.watch ? WATCHED : DAY };
    now.runs = now.runs.map((one) => (one.outcome === "running" ? { ...over, job_id: one.job_id } : one));
    now.jobs = now.jobs.map((view) => ({ ...view, last_run: now.runs[0] }));
  };
  return { answers, presses, finish, now };
}

async function opened(browser, { width, mode, engine, view, name = view, hz }) {
  const phone = width < 700;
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
      const body = answer?.(request.postDataJSON(), url.searchParams);
      if (body === undefined) await route.fulfill({ status: 404, json: { error: `no answer for ${url.pathname}` } });
      else await route.fulfill({ status: Number.isInteger(body?.status) ? body.status : 200, json: body });
    },
  );
  await page.goto(`${base}/e2e/heinzel-jobs.html?mode=${mode}&view=${view}&heinzel=${pip}`);
  const press = (target) => (phone ? target.tap() : target.click());
  let shot = 0;
  /** Every state is checked as it stands: names, contrast, nothing wider than the screen, targets for a finger. */
  const sound = async (state, part) => {
    const target = part ?? page.locator("body");
    await target.scrollIntoViewIfNeeded();
    await page.evaluate(() => Promise.all(document.getAnimations().map((one) => one.finished.catch(() => null))));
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
          .filter((one) => !one.closest(".sr-only")).length,
    );
    assert.equal(wide, 0, `${state} fits the screen at ${width}`);
    if (phone)
      // Of the whole page only the parts this journey is about: the older sections have checks of their own.
      for (const button of await (part ?? page.getByRole("region", { name: PARTS })).getByRole("button").all())
        if (await button.isVisible()) {
          const box = await button.boundingBox();
          assert.ok(box.height >= 43.5, `${await button.textContent()} is large enough for a finger in ${state}`);
        }
  };
  return { page, context, press, sound, errors, phone };
}

const rowOf = (page, title) =>
  page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: new RegExp(`^${title}`), level: 3 }) });

/** The card before the yes: two equal answers, none chosen, none with the focus. */
async function unswayed(card) {
  const answers = card.getByRole("button");
  assert.deepEqual(await answers.allTextContents(), ["Yes, do this", "No"]);
  const looks = await answers.evaluateAll((all) => all.map((node) => node.className));
  assert.equal(new Set(looks).size, 1, "no answer looks like the right one");
  assert.ok(!(await answers.evaluateAll((all) => all.includes(document.activeElement))), "none has the focus");
  return answers;
}

async function says(card, parts) {
  const text = await card.textContent();
  for (const part of parts) assert.ok(text.includes(part), `the card says: ${part}`);
  return text;
}

/** A private life: from nothing to a prepared day, without a command, a folder or a program anywhere. */
async function day(options) {
  const hz = workspace();
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "day", hz });
  const form = page.getByRole("dialog");
  const next = form.getByRole("button", { name: "Next" });
  await page.getByText("No job yet. Pip does something only when you write to it.").waitFor();
  assert.equal(await page.getByRole("region", { name: "Older records" }).count(), 0, "nothing old, no fold");
  await sound("empty");
  await press(page.getByRole("button", { name: "Say what Pip is there for" }));
  await page
    .getByRole("textbox", { name: "What is Pip there for?" })
    .fill("Keep my day in order, so that I can write.");
  await sound("role");
  await press(page.getByRole("button", { name: "Save", exact: true }).first());
  await page.getByText("Keep my day in order, so that I can write.").waitFor();

  await press(page.getByRole("button", { name: "Give it a job" }));
  await form.getByRole("heading", { name: "What should Pip do?" }).waitFor();
  await press(next);
  await form.getByText("Give it a short name.").waitFor();
  await sound("what-missing", form);
  await press(form.getByRole("button", { name: "Prepare my day" }));
  await sound("what", form);
  // A reload keeps what is written.
  await page.reload();
  await press(page.getByRole("button", { name: "Give it a job" }));
  assert.equal(await form.getByRole("textbox", { name: "A short name for the job" }).inputValue(), "Prepare my day");
  await press(next);
  await form.getByRole("heading", { name: "When should Pip do it?" }).waitFor();
  await form.getByText("So it runs: weekdays at 07:00.").waitFor();
  await press(form.getByRole("button", { name: "Another time" }));
  await form.getByLabel("Time 2", { exact: true }).fill("17:00");
  await form.getByText("So it runs: weekdays at 07:00 and 17:00.").waitFor();
  await sound("when", form);
  await press(form.getByRole("button", { name: "Remove 17:00" }));
  await press(next);
  await form.getByRole("heading", { name: "What may Pip do without asking?" }).waitFor();
  assert.ok(await form.getByRole("checkbox", { name: "Calendar" }).isChecked());
  assert.equal(await form.getByLabel("The command").count(), 0, "no command stands in the way");
  await sound("may", form);
  await press(next);

  const card = form.getByRole("region", { name: "A job for Pip: Prepare my day" });
  await card.waitFor();
  const text = await says(card, [
    "Weekdays at 07:00",
    "Read your calendar, in this job only",
    "Everything else it asks you first. That always includes any spending, deleting for good and every email.",
    "Who paysYour subscription, through Claude Code.",
  ]);
  assert.doesNotMatch(text, /folder|command/i);
  const answers = await unswayed(card);
  await sound("card", form);
  await press(answers.first());
  await form.getByText(/^Prepare my day is on\. It runs next (today|tomorrow) at \d\d:\d\d\.$/).waitFor();
  assert.deepEqual(hz.presses, [{ session_id: pip, ask_id: "ask-c", digest: digest("c"), yes: true }]);
  await sound("yes", form);
  await press(form.getByRole("button", { name: "Try it now" }));
  await form.getByText("Pip is working on it. The report comes in the chat.").waitFor();
  await press(form.getByRole("button", { name: "Done" }));
  await form.waitFor({ state: "detached" });

  const row = rowOf(page, "Prepare my day");
  await row.getByText("Working now").first().waitFor();
  hz.finish();
  await row.getByText(/Two meetings, and an hour for yourself/).waitFor({ timeout: scaled(15_000) });
  await sound("list");
  await press(row.getByRole("heading", { name: /^Prepare my day/ }));
  await press(row.getByText(/when you asked/).last());
  await row.getByText("the insurance card", { exact: false }).waitFor();
  assert.equal(await row.getByText(/^What it saw/).count(), 0, "a run without commands has nothing more to open");
  await sound("run");
  await press(row.getByRole("button", { name: "Pause" }));
  await row.getByText("It runs again when you say so.").waitFor();
  await sound("paused");
  await press(row.getByRole("button", { name: "Remove" }));
  const sure = page.getByRole("alertdialog", { name: "Remove Prepare my day?" });
  await sure.waitFor();
  await sound("remove", sure);
  await press(sure.getByRole("button", { name: "Remove" }));
  await page.getByText("No job yet.", { exact: false }).waitFor();
  assert.deepEqual(errors, []);
  await context.close();
}

/** A watch over a project: exact commands in one folder, no shell, and what each of them said. */
async function watch(options) {
  const hz = workspace({ watch: true });
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "watch", hz });
  const form = page.getByRole("dialog");
  const next = form.getByRole("button", { name: "Next" });
  await press(page.getByRole("button", { name: "Give it a job" }));
  await form.getByRole("textbox", { name: "A short name for the job" }).fill(blog.title);
  await form.getByRole("textbox", { name: "What to do, in your own words" }).fill(blog.task);
  await press(next);
  await form.getByLabel("Time 1", { exact: true }).fill("00:25");
  await press(form.getByRole("button", { name: "Another time" }));
  await form.getByLabel("Time 2", { exact: true }).fill("07:25");
  await press(next);
  await press(form.getByRole("button", { name: "Let it run a command" }));
  await form.getByLabel("The folder it runs in").fill("~/blog");
  await form.getByLabel("What does it tell you?").fill("What was written since yesterday");
  await form.getByLabel("The command").fill("git log | head");
  await press(next);
  await form.getByText("One program and its words, no shell.", { exact: false }).waitFor();
  await sound("refused", form);
  await form.getByLabel("The command").fill('git log --format "%h %s" --since {yesterday}');
  assert.deepEqual(await form.locator("ol ol li").allTextContents(), [
    "git",
    "log",
    "--format",
    "%h %s",
    "--since",
    "{yesterday}",
  ]);
  await press(form.getByText("More", { exact: true }));
  await sound("command", form);
  // Leaving asks once, and staying loses nothing.
  await press(form.getByRole("button", { name: "Close" }));
  const leaving = page.getByRole("alertdialog", { name: "Leave without this job?" });
  await leaving.waitFor();
  await sound("leaving", leaving);
  await press(leaving.getByRole("button", { name: "Keep writing" }));
  await press(next);
  const card = form.getByRole("region", { name: `A job for Pip: ${blog.title}` });
  await card.waitFor();
  await says(card, [
    "Every day at 00:25 and 07:25",
    "Run this command in ~/blog",
    "The whole path: /Users/ada/blog",
    'git log --format "%h %s" --since {yesterday}',
    "Whoever can change that folder can change what they do.",
  ]);
  await sound("card", form);
  await press((await unswayed(card)).first());
  await press(form.getByRole("button", { name: "Try it now" }));
  await press(form.getByRole("button", { name: "Done" }));
  hz.finish();
  const row = rowOf(page, blog.title);
  await row.getByText(/One thing needs you/).waitFor({ timeout: scaled(15_000) });
  await press(row.getByRole("heading", { name: /^Look after the blog/ }));
  await press(row.getByText(/when you asked/).last());
  await press(row.getByText("What it saw (3)"));
  for (const word of ["answered", "no answer in time", "not found"])
    await row.getByText(word, { exact: true }).waitFor();
  assert.equal(await row.locator("pre img").count(), 0, "what a command prints is text");
  await row.getByText("<img src=x onerror=alert(1)>", { exact: false }).waitFor();
  await sound("saw");
  assert.deepEqual(errors, []);
  await context.close();
}

/** What a Heinzel asks: more freedom in a job, a text that changed under the press, and a no. */
async function answer(options) {
  const on = { job: blog, state: "on", problem: "", next_run: at(5), last_run: run("run-1"), open_ask: null };
  const wish = asked(more, "a", {
    by: "heinzel",
    why: "Twice this week a comment waited for two days. I could tell you the same morning.",
    approved: blog,
    takes_over: { what: "The evening check", where: "the calendar of your old laptop", beside: true },
  });
  const newer = { ...wish, ask_id: "ask-b", digest: digest("b"), why: "And the disk is almost full." };
  const hz = workspace({
    jobs: [{ ...on, open_ask: wish }],
    asks: [wish],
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
    refuse: { old: wish.digest, next: newer },
  });
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "asks", hz });
  const card = page.getByRole("region", { name: "Pip wants more freedom in Look after the blog" });
  await card.waitFor();
  const text = await card.textContent();
  const order = [
    "How full the disk isNew",
    "Read your calendar, in this job onlyNew",
    "Already allowed",
    "Links that lead nowhere",
  ];
  assert.deepEqual(
    order.map((part) => text.indexOf(part)).toSorted((a, b) => a - b),
    order.map((part) => text.indexOf(part)),
  );
  assert.ok(text.includes("Exit codes 0 and 1 count as an answer."));
  await sound("more");
  await press(card.getByRole("button", { name: "Yes, do this" }));
  await card.getByText("This question has changed.", { exact: false }).waitFor();
  await card.getByText("And the disk is almost full.").waitFor();
  await sound("changed", card);
  await press(card.getByRole("button", { name: "No", exact: true }));
  await page.getByText("All right. Nothing changed.").waitFor();
  assert.deepEqual(
    hz.presses.map(({ digest: named, yes }) => [named, yes]),
    [
      [digest("a"), true],
      [digest("b"), false],
    ],
  );
  await sound("no");
  // What an older Heinzel still holds stands folded at the foot, and only that.
  const older = page.getByRole("region", { name: "Older records" });
  await older.getByText("Associated files").waitFor({ state: "detached" });
  await press(older.getByRole("heading", { name: "Older records" }));
  await older.getByText("Google Doc", { exact: false }).first().waitFor();
  assert.doesNotMatch(await older.textContent(), /could not|Notification drafts|Connected read|Skill draft/);
  await sound("older");
  assert.deepEqual(errors, []);
  await context.close();
}

/** A team at work: Today shows the same card, and what stands after the yes. */
async function today(options) {
  const hz = workspace({
    asks: [
      asked(talks, "d", { by: "heinzel", why: "You looked for the same notes before every one-to-one last week." }),
    ],
  });
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "today", hz });
  const card = page.getByRole("region", { name: "Pip wants a job: Get my one-to-ones ready" });
  await card.waitFor();
  await sound("card");
  await press(card.getByRole("button", { name: "Yes, do this" }));
  await page.getByText(/^Get my one-to-ones ready is on\./).waitFor();
  await sound("yes");
  assert.deepEqual(errors, []);
  await context.close();
}

const born = "hz-01ARZ3NDEKTSV4RRFFQ69G5FBB";
const kuno = {
  name: "Kuno",
  role: "Tells you the time, once an hour.",
  appearance: { age: "old", beard: "long", hat: "ochre", shirt: "blue", build: "round", accessories: [] },
  jobs: [
    {
      job_id: "job-time",
      title: "Tell the time",
      task: "Send me a notification with the current time.",
      when: { times: [], days: [], every_minutes: 60 },
      may: [],
      tell: "every-time",
      minutes: 5,
    },
  ],
};
const helga = {
  name: "Helga",
  role: "Reads your mail and your calendars and writes you a short brief for the day.",
  appearance: { age: "grown", beard: "none", hat: "green", shirt: "rose", build: "regular", accessories: ["scarf"] },
  jobs: [
    {
      job_id: "job-brief",
      title: "Morning brief",
      task: "Look at my mail and my calendars. Say what is on today, which mails need an answer and what to watch out for.",
      when: { times: ["07:00"], days: [], every_minutes: null },
      may: read("mail", "calendar"),
      tell: "never",
      today: true,
      minutes: 5,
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
      ["Every hour, on the hour", "A notification each time", "Needs no access to anything of yours"],
      /^Created\. The first notification is on its way, the next one comes (tomorrow )?at \d\d:\d\d\.$/,
    ],
    [
      helga,
      "Create a calendar assistant, let's call her Helga. She writes me a brief every morning from my mail and my calendars.",
      "You named no time, so I suggest 07:00.",
      [
        "Morning brief, every day at 07:00",
        "Its report stands on Today",
        "Reads your mail",
        "Reads your calendars",
        "Any spending",
      ],
      /^Created\. It is writing its first report, the next one comes (tomorrow )?at \d\d:\d\d\.$/,
    ],
  ]) {
    const said = (seq, role, text) => ({ id: `m${seq}`, seq, role, text, status: "completed", at: at(0) });
    const hz = workspace({
      asks: [asked(null, "e", { by: "heinzel", heinzel })],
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
    await says(card, [heinzel.role, ...facts]);
    assert.deepEqual(await card.getByRole("button").allTextContents(), [`Create ${heinzel.name}`, "Not now"]);
    assert.equal(await card.getByRole("textbox").count(), 0, "nothing on the card is typed into");
    await sound("card", card);
    const told = card.getByText(heinzel.jobs[0].task);
    assert.ok(!(await told.isVisible()), "the prompt is closed until somebody wants to read it");
    await press(card.getByText("What it will be told"));
    await told.waitFor();
    await sound("told", card);
    await press(card.getByRole("button", { name: `Create ${heinzel.name}` }));
    await page.getByText(after).waitFor();
    assert.deepEqual(hz.presses, [{ session_id: pip, ask_id: "ask-e", digest: digest("e"), yes: true }]);
    const link = page.getByRole("link", { name: `Open ${heinzel.name}` });
    assert.equal(await link.getAttribute("href"), `/heinzel/${born}`);
    await sound("created", link);
    assert.deepEqual(errors, []);
    await context.close();
  }
}

const BRIEF = `Good morning. **Two meetings, and an hour for yourself** before noon.

## On today

- 09:30 The team, 30 minutes. The agenda is empty; last week you wanted to talk about the holidays.
- 14:00 The dentist, Lindenweg 4. Leave at 13:35, and take the insurance card.
- 18:30 Mia plays the flute at school. It stands in the family calendar only.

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
  await page.getByRole("region", { name: "Chat" }).getByText("Say hello to Pip.").waitFor();
  assert.deepEqual(errors, []);
  await context.close();
}

/** Heinzels can't work through every AI yet: the chat says so before anybody types, and shows where to change it. */
async function otherAi(options) {
  const hz = workspace({ ai: "codex" });
  const { page, context, sound, errors } = await opened(options.browser, { ...options, view: "chat", name: "ai", hz });
  await page.getByText("Heinzels work through Claude Code for now. This hz uses Codex.").waitFor();
  const choose = page.getByRole("link", { name: "Choose Claude Code" });
  assert.match(await choose.getAttribute("href"), /[?&]settings=ai$/);
  assert.ok(await page.getByRole("textbox", { name: "Message Pip" }).isEnabled());
  await sound("other", choose);
  assert.deepEqual(errors, []);
  await context.close();
}

/** In the chat a run is one line; what hz can't do yet is a sentence, and a no still goes through. */
async function chat(options) {
  const TASK = "Look at my calendar and prepare my day.";
  const began = { run_id: "run-1", job_id: "job-day", title: "Prepare my day", meant_for: "2026-03-03T06:00:00Z" };
  const said = (seq, role, text, more = {}) => ({ id: `m${seq}`, seq, role, text, status: "completed", ...more });
  const hz = workspace({
    asks: [
      asked(null, "e", {
        by: "heinzel",
        why: "The meals are a work of their own, and I would forget them beside your days.",
        heinzel: {
          name: "Mo",
          role: "Plan what we eat, so that nobody has to think of it at six.",
          appearance: {},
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
  await page.getByText("All right. Nothing was created.").waitFor();
  assert.deepEqual(errors, []);
  await context.close();
}

/** The first meeting asks what the Heinzel is there for, in the person's words, and hz keeps them. */
async function meet(options) {
  const hz = workspace();
  const { page, context, press, sound, errors } = await opened(options.browser, { ...options, view: "meet", hz });
  const role = page.getByRole("textbox", { name: "What is it there for?" });
  await role.waitFor();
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

/** Each width and each engine sees light and dark once; for pictures, or for one alone, all of them. */
const modes = (engine, width) =>
  pictures || only ? ["light", "dark"] : [(engine === "chromium") === (width === 390) ? "light" : "dark"];

const server = await journeyServer("heinzel-jobs");
await server.listen();
const address = server.httpServer.address();
assert(address && typeof address !== "string");
const base = `http://127.0.0.1:${address.port}`;
const outcomes = [];
try {
  for (const [engine, launcher] of [
    ["chromium", chromium],
    ["webkit", webkit],
  ]) {
    const widths = [390, 1280].filter((width) => !only || only === `${engine}-${width}`);
    if (widths.length === 0) continue;
    const browser = await launcher.launch();
    try {
      for (const width of widths)
        for (const mode of modes(engine, width)) {
          const options = { browser, engine, width, mode };
          try {
            for (const walk of [created, otherAi, report, day, watch, answer, today, chat, meet])
              if (!walked || walk.name === walked) await walk(options);
          } catch (error) {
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
      await browser.close();
    }
  }
  console.log(JSON.stringify(outcomes));
} finally {
  await server.close();
}
