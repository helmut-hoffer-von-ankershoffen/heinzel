import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { onMenuAction } from "@/about/menu";
import { posted, renderPage } from "@/test/heinzelPage";
import { cardDone, heinzelJobs, helga, job, kuno, pip, reads, run, suggest, view } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { CardResult } from "./CardResults";
import { JobAsks } from "./JobAsks";
import { NewHeinzelCard } from "./NewHeinzelCard";
import type { CardDone, HeinzelJobs, NewHeinzel, Source } from "./types";

const born = "hz-01ARZ3NDEKTSV4RRFFQ69G5FBB";
const facts = () => screen.getAllByRole("listitem").map((item) => item.textContent);

const setting = (key: string, value: unknown) => ({ section: "system.notify", key, value });
const pushed = (more: object = {}) => ({
  feature: true,
  on: true,
  kinds: { heinzel: true },
  devices: [{ platform: "ios", name: "iPhone" }],
  detail: "",
  share: false,
  ...more,
});
/** What this hz is like: on a Mac, with Claude's plan, notifications on, no phone. */
const thisHz = ({ settings = [] as object[], push = pushed({ on: false }), platform = "darwin", ai = {} } = {}) => ({
  "/api/system/config/show": { settings },
  "/api/system/daemon/status": { installed: true, platform },
  "/api/system/notify/push": push,
  "/api/ai/models": { access: "claude-code", title: "Claude Code", billing: "plan", models: [], efforts: [], ...ai },
});
function show(heinzel: NewHeinzel, more: Parameters<typeof thisHz>[0] = {}, unable: string | null = null) {
  mockApi(thisHz(more));
  renderPage(
    <NewHeinzelCard heinzel={heinzel} home="/Users/ada" busy={false} unable={unable} onAnswer={() => undefined} />,
  );
}

it("answers before the press: when, where, what it needs, what it uses, and how to end it", async () => {
  show(kuno);
  expect(screen.getByRole("region", { name: "Kuno" })).toHaveTextContent("Tells you the time, once an hour.");
  await screen.findByText("Uses a little of your Claude plan");
  await screen.findByText(/on this Mac$/);
  expect(facts()).toEqual([
    "Every hour, on the hour, day and night",
    "A notification each time, on this Mac",
    "Needs no access to anything of yours",
    "Uses a little of your Claude plan",
    "Change, pause or retire Kuno at any time",
  ]);
  expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Create Kuno", "Not now"]);
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("names the job with its time, the Today page, and that it only reads", async () => {
  show(helga);
  await screen.findByText("Uses a little of your Claude plan");
  expect(facts()).toEqual([
    "Morning brief, every day at 07:00",
    "Shows its report on your Today page",
    "Reads your mail",
    "Reads your calendars",
    "Only reads, changes and deletes nothing",
    "The text of your mail and your calendars goes to Claude, its AI",
    "Uses a little of your Claude plan",
    "Change, pause or retire Helga at any time",
  ]);
});

it("says how hard it thinks only when the person spoke of it", async () => {
  show({ ...kuno, jobs: kuno.jobs.map((job) => ({ ...job, thinking: "thorough" as const })) });
  await screen.findByText("Uses a little of your Claude plan");
  expect(facts()).toContain("Thinks thoroughly each time, which uses the most");
});

it("says that it tells with a sound only when the person asked for one", async () => {
  show({ ...kuno, jobs: kuno.jobs.map((job) => ({ ...job, tell: "every-time" as const, with_sound: true })) });
  await screen.findByText("Uses a little of your Claude plan");
  expect(facts()).toContain("Its notifications come with a sound");
});

const calendars = (more: object) => ({ provider: "larch", read: [], switched_off: [], problem: "", ...more });
const from = (data: "mail" | "calendar", more: Partial<Source> = {}): Source => ({
  data,
  provider: "larch-mail",
  beside: [],
  accounts: [],
  others: [],
  problem: "",
  partly: "",
  ...more,
});
const showFrom = (sources: Source[], more: object = {}) => {
  mockApi({ ...thisHz(), "/api/org/calendars": calendars(more) });
  renderPage(<NewHeinzelCard heinzel={helga} sources={sources} busy={false} onAnswer={() => undefined} />);
};
it.each([
  ["all of them", { read: ["Ada", "Family", "Chess club"] }, "Reads your calendars: Ada, Family and Chess club"],
  [
    "one switched off",
    { read: ["Ada", "Chess club"], switched_off: ["Family"] },
    "Reads your calendars: Ada and Chess club. Switched off, so not read: Family",
  ],
  ["a long list", { read: "ABCDEFGH".split("") }, "Reads your calendars: A, B, C, D, E and 3 more"],
  ["a connector that lists none", {}, "Reads your calendars"],
])("names the calendars, so the family's is seen or missed: %s", async (_, more, words) => {
  showFrom([], more);
  await waitFor(() => expect(facts()).toContain(words));
});

it("says where it reads from, and who is connected too but not read", async () => {
  showFrom([from("mail", { others: ["github", "spare-mail"] }), from("calendar", { provider: "larch-days" })]);
  expect(await screen.findByText("Reads your mail: Larch Mail. Not read: GitHub and Spare Mail")).toBeVisible();
  // Until the names are there, and where there are none: who gives them.
  expect(screen.getByText("Reads your calendars: Larch Days")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Open Settings" })).toBeNull();
});

it("says that only the main calendar is read, with a press that looks for an update", async () => {
  const note = "Only your main calendar is read so far. An update may bring the others.";
  const updates = vi.fn();
  const stop = onMenuAction(["updates"], updates);
  showFrom([from("calendar", { provider: "larch-days" })], { sources_note: note, problem: null });
  expect(await screen.findByText(note)).toBeVisible();
  expect(screen.getByText("Reads your calendars: Larch Days")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Check for updates" }));
  stop();
  expect(updates).toHaveBeenCalledOnce();
  expect(screen.queryByRole("button", { name: "Open Settings" })).toBeNull();
});

it("names every connector that is read, also while one of them can't be", async () => {
  const partly = "You are not signed in to Spare Mail. Sign in there in Settings.";
  showFrom([from("mail", { beside: ["spare-mail"], partly })]);
  expect(await screen.findByText("Reads your mail: Larch Mail and Spare Mail")).toBeVisible();
  expect(facts()).toEqual(expect.arrayContaining([partly]));
});

it("says before the press what can't be read here yet, with the way to mend it", async () => {
  const none = "No mailbox is connected yet. Connect one in Settings.";
  showFrom([from("mail", { provider: "", problem: none }), from("calendar")], { read: ["Ada"] });
  expect(await screen.findByText("Reads your calendars: Ada")).toBeVisible();
  expect(facts()).toEqual(expect.arrayContaining(["Reads your mail", none]));
  expect(screen.getByRole("button", { name: "Create Helga" })).toBeEnabled();
  await userEvent.click(screen.getByRole("button", { name: "Open Settings" }));
  await expectAccessible(document.body);
});

it("promises nothing about reading alone where a Heinzel works in a folder", () => {
  show({ ...helga, access: { may: [{ kind: "folder", folder: "/Users/ada/blog", rehearsal: false }] } });
  expect(facts()).toContain("Works in ~/blog by itself, with your rights and internet");
  expect(screen.queryByText(/Only reads/)).toBeNull();
});

it.each<[string, Parameters<typeof thisHz>[0], string]>([
  ["a phone that gets them", { push: pushed() }, "A notification each time, on this Mac and your iPhone"],
  ["a phone, but push is off", { push: pushed({ on: false }) }, "A notification each time, on this Mac"],
  [
    "a phone that gets no Heinzel's",
    { push: pushed({ kinds: { heinzel: false } }) },
    "A notification each time, on this Mac",
  ],
  [
    "two phones and a tablet",
    { push: pushed({ devices: ["iPhone", "iPhone", "iPad"].map((name) => ({ platform: "ios", name })) }) },
    "A notification each time, on this Mac, your iPhone and your iPad",
  ],
  ["another computer", { platform: "linux" }, "A notification each time, on this computer"],
  [
    "none from the system",
    { settings: [setting("native", false)] },
    "A notification each time, in this app while it is open",
  ],
  [
    "all off",
    { settings: [setting("heinzel", false)] },
    "A notification each time, but notifications are off in Settings",
  ],
  [
    "Quiet mode",
    { settings: [setting("quiet", true)] },
    "A notification each time, kept silent while Quiet mode is on",
  ],
])("says where a notification appears, only as it is here: %s", async (_, more, words) => {
  show(kuno, more);
  await waitFor(() => expect(facts()).toContain(words));
});

it.each([
  [{ access: "claude-code", title: "Claude Code", billing: "api" }, "Uses Claude Code, billed by use"],
  [{ access: "larch", title: "Larch models", billing: null }, "Uses Larch models"],
])("says whose AI does the work: %j", async (ai, words) => {
  show(kuno, { ai });
  expect(await screen.findByText(words)).toBeVisible();
});

it("says that it can't work yet instead of what it would use", async () => {
  show(kuno, {}, "Heinzels can't work through Codex yet. Choose another AI in Settings, AI.");
  await screen.findByText(/on this Mac$/);
  expect(facts()).toContain(
    "It can't work yet. Heinzels can't work through Codex yet. Choose another AI in Settings, AI.",
  );
  expect(screen.queryByText(/Claude plan/)).toBeNull();
  expect(screen.getByRole("button", { name: "Create Kuno" })).toBeEnabled();
});

it("shows the title and every character of the task without a press, also for a job every hour", () => {
  const hidden = job({ ...kuno.jobs[0], title: "The \u200btime", task: "Say the time.\nThen\u200b stop." });
  show({ ...kuno, jobs: [hidden] });
  expect(screen.getByText("The \\u{200b}time")).toBeVisible();
  expect(screen.getByText(/Say the time\./)).toBeVisible();
  expect(screen.getByText(/Say the time\./).textContent).toBe("Say the time.\nThen\\u{200b} stop.");
});

it("shows word for word what stands fixed for each run, and nothing where nothing does", () => {
  const fixed = [
    { name: "REHEARSAL", value: "1\u200b" },
    { name: "RUN", value: "{run}" },
  ];
  show({ ...kuno, jobs: [job({ ...kuno.jobs[0], setup: { fixed, ask_first: "tools/may-run --today" } })] });
  const stands = screen.getByRole("region", { name: "Fixed for each run" });
  expect(stands).toHaveTextContent("REHEARSAL=1\\u{200b} RUN={run}");
  expect(stands).toHaveTextContent("In place of {run} stands hz's own name for the run.");
  expect(within(stands).getByText("tools/may-run --today")).toBeVisible();
  cleanup();
  show(kuno);
  expect(screen.queryByRole("region", { name: "Fixed for each run" })).toBeNull();
});

function hz(after: HeinzelJobs) {
  let done: CardDone[] = [];
  const jobs = () => heinzelJobs({ asks: done.length > 0 ? [] : [suggest(kuno)], done });
  return mockApi({
    ...thisHz(),
    "/api/heinzel/jobs": (request: Request) =>
      new URL(request.url).searchParams.get("session_id") === born ? after : jobs(),
    "/api/heinzel/answer-ask": async (request: Request) => {
      const { yes } = await request.clone().json();
      const made = { session_id: born, name: "Kuno", did: "made", says: "" } as const;
      done = [cardDone({ about: "heinzel", yes, ...(yes ? made : { did: "nothing", says: "" }) })];
      return { ...jobs(), created: yes ? born : null };
    },
  });
}

const [time] = kuno.jobs;
const soon = () => new Date(Date.now() + 60_000).toISOString();
const bornJobs = (last: HeinzelJobs["jobs"][number]["last_run"]) =>
  heinzelJobs({ session_id: born, access: reads(), jobs: [view({ job: time, next_run: soon(), last_run: last })] });

it("creates it with one press, then says what comes, and where it is changed or stopped", async () => {
  const { calls } = hz(bornJobs(run({ outcome: "running", seconds: null })));
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  await userEvent.click(await screen.findByRole("button", { name: "Create Kuno" }));
  expect(
    await screen.findByText(
      /^Created\. The first notification is on its way, the next one comes (tomorrow )?at \d\d:\d\d\.$/,
    ),
  ).toBeVisible();
  expect(screen.queryByRole("button", { name: "Create Kuno" })).toBeNull();
  expect(screen.getByText("You can change, pause or retire Kuno at any time.")).toBeVisible();
  expect(screen.getAllByRole("link").map((link) => link.textContent)).toEqual(["Open Kuno"]);
  expect(screen.getByRole("link", { name: "Open Kuno" })).toHaveAttribute("href", `/heinzel/${born}`);
  const [press] = posted(calls, "/heinzel/answer-ask");
  expect(await press?.json()).toEqual({
    session_id: pip,
    ask_id: "ask-blog-0001",
    digest: "a".repeat(64),
    yes: true,
  });
});

it("leads to Today where the report will stand", async () => {
  mockApi({ "/api/heinzel/jobs": heinzelJobs({ session_id: born, jobs: [view({ job: job({ today: true }) })] }) });
  renderPage(
    <CardResult chat={pip} of={cardDone({ about: "heinzel", did: "made", session_id: born, name: "Helga" })} />,
  );
  await screen.findByRole("link", { name: "Open Today" });
  const links = screen.getAllByRole("link").map((link) => [link.textContent, link.getAttribute("href")]);
  expect(links).toEqual([
    ["Open Today", "/"],
    ["Open Helga", `/heinzel/${born}`],
  ]);
});

it("creates nobody on Not now", async () => {
  hz(bornJobs(null));
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  await userEvent.click(await screen.findByRole("button", { name: "Not now" }));
  expect(await screen.findByText("Nothing was changed.")).toBeVisible();
  await waitFor(() => expect(screen.queryByRole("region", { name: "Kuno" })).toBeNull());
  expect(screen.queryByRole("link")).toBeNull();
});
