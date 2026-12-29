// The skills of your Heinzels: the list, one of them, one brought in, and the question about one. Made-up data only.
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { keys } from "@/api/keys";
import { Providers, queryClient } from "@/app/providers";
import { JobAsks } from "@/heinzel/jobs/JobAsks";
import type { HeinzelAsk } from "@/heinzel/jobs/types";
import { DRAFT_PREFIX } from "@/lib/keptDrafts";
import { posted, renderPage } from "@/test/heinzelPage";
import { ask, cardDone, heinzelJobs, pip } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import type { HeinzelSkills as List, Skill, SkillRow, SkillUser, SkillVersion } from "./queries";
import { SkillPage } from "./SkillPage";
import { SkillsLine } from "./SkillsLine";
import { SkillsPage } from "./SkillsPage";

const row = (more: Partial<SkillRow> = {}): SkillRow => ({
  name: "water-the-plants",
  title: "Water the plants",
  description: "Water the plants. Use it when they are dry.",
  state: "on",
  workspace: "",
  comes_with: "",
  leaving: "",
  source: "",
  after_reading: false,
  by: { heinzel: pip, name: "Pip", turn: "t-1", through: [] },
  at: "2026-03-04T07:00:00Z",
  version: 2,
  files: [],
  needs: [],
  users: [],
  times: 0,
  well: 0,
  wrong: 0,
  last: null,
  goes: null,
  made: null,
  now: null,
  ...more,
});

const version = (number: number, what: string) => ({
  number,
  what,
  why: "",
  undoes: null,
  after_reading: false,
  by: { heinzel: pip, name: "Pip", turn: "t-1", through: [] },
  at: "2026-03-04T07:00:00Z",
  how: "" as const,
  yes: false,
  session: "",
  cursor: null,
  yours: false,
});

const skill = (more: Partial<Skill> = {}): Skill => ({
  ...row(),
  text: "1. Look into the greenhouse.",
  head: {},
  texts: {},
  left_out: [],
  versions: [version(2, "changed"), version(1, "made")],
  uses: [],
  print: "p2",
  folder: "/made-up/Skills/water-the-plants",
  ...more,
});

const day = 24 * 60 * 60_000;
const ago = (days: number) => new Date(Date.now() - days * day).toISOString();
/** A version as an hz that notes the maker tells it; without a Heinzel its person wrote it. */
const told = (number: number, heinzel: string | null, name: string, days: number): SkillVersion => ({
  ...{ number, what: number === 1 ? "made" : "changed", why: "", undoes: null, after_reading: false },
  ...{ by: { heinzel, name, turn: "", through: [] }, at: ago(days), how: "", yes: false },
  ...{ session: "", cursor: null, yours: false },
});

const list = (...skills: SkillRow[]): List => ({ skills, folder: "/made-up/Skills", problems: [], learns: "on" });
const use = {
  heinzel: pip,
  name: "Pip",
  at: "2026-03-04T07:00:00Z",
  version: 2,
  turn: "t-2",
  job: "plants",
  run: "run-1",
  went: "well" as const,
  why: "",
};

function open(path: string, answers: Record<string, unknown>) {
  sessionStorage.setItem("hz.token", "test-token");
  const api = mockApi({
    "/api/heinzel/sessions": { sessions: [{ session_id: pip, name: "Pip", state: "asleep", appearance: {} }] },
    ...answers,
  });
  const router = createMemoryRouter(
    [
      { path: "/heinzel/skills", element: <SkillsPage /> },
      { path: "/heinzel/skill/:name", element: <SkillPage /> },
    ],
    { initialEntries: [path] },
  );
  const page = render(
    <Providers client={queryClient()}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return { ...api, ...page, router };
}

it("lists what each skill is for, who used it last and how it went, and what waits", async () => {
  const waits = row({ name: "greet", title: "Greet", description: "Greet a guest.", state: "waits" });
  const used = row({ times: 3, well: 2, wrong: 1, last: use });
  const { container, router } = open("/heinzel/skills", { "/api/heinzel/skills": list(waits, used) });
  const [first, second] = await screen.findAllByRole("listitem");
  expect(first).toHaveTextContent("Waits for your yes");
  expect(second).toHaveTextContent(/Pip used it .* · used 3 times · 2 went well · 1 went wrong/);
  await expectAccessible(container);
  await userEvent.click(within(second as HTMLElement).getByRole("button"));
  expect(router.state.location.pathname).toBe("/heinzel/skill/water-the-plants");
});

it("says how to get a first one, and that a Heinzel can write one by itself only where it does", async () => {
  const itself = /A Heinzel can also write one by itself/;
  for (const [learns, says] of [
    ["on", true],
    ["off", false],
    [undefined, false],
  ] as const) {
    open("/heinzel/skills", { "/api/heinzel/skills": { ...list(), learns } });
    expect(await screen.findByText(/Remember how we did this as a skill/)).toBeVisible();
    expect(screen.queryByText(itself) !== null).toBe(says);
    cleanup();
  }
});

it("says on the page of all skills whose each is, and that hz's own are not for Heinzels", async () => {
  const made = told(1, pip, "Pip", 30);
  open("/heinzel/skills", {
    "/api/heinzel/skills": list(
      row({ made, now: told(2, null, "", 1), by: told(2, null, "", 1).by }),
      row({ name: "greet", title: "Greet", made: told(1, null, "", 3) }),
      row({ name: "late", title: "Late", version: 3 }),
      row({ name: "bake", title: "Bake", source: "a folder" }),
      row({ name: "sort", title: "Sort", comes_with: "larch" }),
      row({ name: "pack", title: "Pack", comes_with: "personal" }),
    ),
  });
  const rows = (await screen.findAllByRole("listitem")).map((one) => one.textContent);
  expect(rows[0]).toContain("by Pip · Not used yet");
  expect(rows[1]).toContain("by you · Not used yet");
  // Who wrote a later version is not who made it.
  expect(rows[2]).not.toContain("by ");
  expect(rows[3]).toContain("Brought in from a folder · Not used yet");
  expect(rows[4]).toContain("Comes with larch. Only to read.");
  expect(rows[5]).toContain("From your own skill folder. Only to read.");
  expect(screen.getByText(/Your Heinzels do not use those\.$/)).toBeVisible();
});

it("says on its page who made a skill, whose idea each version was and where it was said, and undoes what is shown", async () => {
  const made = {
    ...told(1, pip, "Pip", 30),
    why: "You showed me twice",
    how: "own" as const,
    session: pip,
    cursor: "m4",
    yours: true,
  };
  // A place where the person said nothing is not told as said.
  const now = { ...told(2, null, "", 1), session: pip, cursor: "m9" };
  const { calls, router, container } = open("/heinzel/skill/water-the-plants", {
    "/api/heinzel/skill": skill({ made, now, by: now.by, at: now.at, versions: [now, made] }),
    "/api/heinzel/skill-undo": { status: 409, body: { error: "Another version counts by now" } },
  });
  expect(await screen.findByText(/^Pip wrote it on /)).toBeVisible();
  expect(screen.getByText(/^Version 2, written by you yesterday/)).toBeVisible();
  expect(screen.getByText("Pip's own idea.")).toBeVisible();
  await expectAccessible(container);
  await userEvent.click(screen.getByRole("button", { name: "Undo the last change" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Another version counts by now.");
  const [press] = posted(calls, "/heinzel/skill-undo");
  expect(await press?.json()).toEqual({ name: "water-the-plants", version: 2 });
  expect(screen.getAllByRole("button", { name: /^Where it was said/ })).toHaveLength(1);
  expect(screen.getByRole("button", { name: "Where it came from: Version 2" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Where it was said: Version 1" }));
  expect(router.state.location.search).toBe(`?chat=${pip}`);
  expect(router.state.location.state).toMatchObject({ conversationJump: { sessionId: pip, cursor: "m4" } });
});

it("shows a skill from elsewhere whole, and brings in exactly that text", async () => {
  const there = skill({ name: "greet", title: "Greet", needs: ["web"], state: "waits", print: "seen-1", version: 1 });
  const { calls, router } = open("/heinzel/skills", {
    "/api/heinzel/skills": list(),
    "/api/heinzel/skill": there,
    "/api/heinzel/skill-bring-in": there,
  });
  await userEvent.click(await screen.findByRole("button", { name: "Bring one in" }));
  await userEvent.type(screen.getByRole("textbox", { name: "Or where it is on this Mac" }), "/made-up/greet");
  await userEvent.click(screen.getByRole("button", { name: "Show it" }));
  expect(await screen.findByText("1. Look into the greenhouse.")).toBeVisible();
  expect(screen.getByText(/It asks for the web\. A skill gives no right/)).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Bring it in" }));
  await waitFor(() => expect(router.state.location.pathname).toBe("/heinzel/skill/greet"));
  const bodies = await Promise.all(posted(calls, "/heinzel/skill-bring-in").map((one) => one.json()));
  expect(bodies).toEqual([
    { place: "/made-up/greet", name: "", seen: "" },
    { place: "/made-up/greet", name: "Greet", seen: "seen-1" },
  ]);
});

it("offers a folder on a computer, and only a file on an iPhone, whose older systems would open the camera", async () => {
  const bringing = async () => {
    const page = open("/heinzel/skills", { "/api/heinzel/skills": list() });
    await userEvent.click(await screen.findByRole("button", { name: "Bring one in" }));
    expect(screen.getByRole("button", { name: "Choose a file" })).toBeVisible();
    return page;
  };
  const { unmount } = await bringing();
  expect(screen.getByRole("button", { name: "Choose a folder" })).toBeVisible();
  unmount();
  const agent = vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)");
  await bringing();
  expect(screen.queryByRole("button", { name: "Choose a folder" })).toBeNull();
  agent.mockRestore();
});

it("opens one with its steps, and switches it off for one Heinzel", async () => {
  const off = { heinzel: pip, name: "Pip", times: 0, last: null, jobs: [], off: true, well: 0, wrong: 0 };
  const { calls, container } = open("/heinzel/skill/water-the-plants", {
    "/api/heinzel/skill": skill(),
    "/api/heinzel/skill-switch": skill({ users: [off] }),
  });
  expect(await screen.findByRole("heading", { level: 1, name: "Water the plants" })).toBeVisible();
  const toggle = await screen.findByRole("switch", { name: "Pip can use it" });
  expect(toggle).toBeChecked();
  await userEvent.click(toggle);
  await waitFor(() => expect(toggle).not.toBeChecked());
  const [press] = posted(calls, "/heinzel/skill-switch");
  expect(await press?.json()).toEqual({ name: "water-the-plants", heinzel: pip, on: false });
  await expectAccessible(container);
});

it("saves over the text that was on the screen", async () => {
  const { calls } = open("/heinzel/skill/water-the-plants", {
    "/api/heinzel/skill": skill(),
    "/api/heinzel/skill-save": skill({ text: "Rain does it.", version: 3 }),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const steps = screen.getByRole("textbox", { name: "Steps" });
  await userEvent.clear(steps);
  await userEvent.type(steps, "Rain does it.");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Rain does it.")).toBeVisible();
  const [press] = posted(calls, "/heinzel/skill-save");
  expect(await press?.json()).toMatchObject({ name: "water-the-plants", text: "Rain does it.", saw: "p2", new: false });
});

it("lets one that lies in the folder in only with a yes to its text", async () => {
  const { calls } = open("/heinzel/skill/water-the-plants", {
    "/api/heinzel/skill": skill({ state: "waits", print: "p1" }),
    "/api/heinzel/skill-allow": skill(),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Yes, use it" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Yes, use it" })).toBeNull());
  const [press] = posted(calls, "/heinzel/skill-allow");
  expect(await press?.json()).toEqual({ name: "water-the-plants", saw: "p1" });
});

it("has no undo on its page once only the first version is left", async () => {
  // 4 was taken back, and 3 had taken back 2: before them there is only the first.
  const versions = [
    { ...version(5, "undone"), undoes: 4 },
    version(4, "changed"),
    { ...version(3, "undone"), undoes: 2 },
    version(2, "changed"),
    version(1, "made"),
  ];
  open("/heinzel/skill/water-the-plants", { "/api/heinzel/skill": skill({ version: 5, versions }) });
  expect(await screen.findByRole("button", { name: "Put in the trash" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Undo the last change" })).toBeNull();
  cleanup();
  const again = versions.slice(1);
  open("/heinzel/skill/water-the-plants", { "/api/heinzel/skill": skill({ version: 4, versions: again }) });
  expect(await screen.findByRole("button", { name: "Undo the last change" })).toBeVisible();
});

it("asks for a skill with all of it on the card, and says what it asks for", async () => {
  const wanted = {
    did: "new" as const,
    name: "water-the-plants",
    new_name: "",
    description: "Water the plants.",
    text: "1. Look.\n2. Water.",
    files: {},
    was_description: "",
    was_text: "",
    was_files: {},
    needs: ["web" as const],
    saw: "",
    runs: [],
  };
  let now = heinzelJobs({ asks: [ask({ access: null, skill: wanted, why: "" })] });
  mockApi({
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": () => {
      now = heinzelJobs({ done: [cardDone({ about: "skill", says: "the skill “water-the-plants”" })] });
      return now;
    },
  });
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  const card = await screen.findByRole("region", { name: "Should I write down a new skill: Water the plants?" });
  expect(card).toHaveTextContent("1. Look. 2. Water.");
  expect(card).toHaveTextContent("A skill gives no right");
  await userEvent.click(within(card).getByRole("button", { name: "Yes" }));
  expect(await screen.findByText("Saved: the skill “water-the-plants”.")).toBeVisible();
});

it("says after a yes to the trash that it is there, and not where to find it", async () => {
  let now = heinzelJobs({ asks: [card("retire", "bake")] });
  mockApi({
    "/api/heinzel/jobs": () => now,
    "/api/heinzel/answer-ask": () => {
      const says = "the skill “bake” is in the trash for 30 days";
      now = heinzelJobs({ done: [cardDone({ ...{ ask_id: card("retire", "bake").ask_id, about: "skill" }, says })] });
      return now;
    },
  });
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  await userEvent.click(await screen.findByRole("button", { name: "Yes" }));
  expect(await screen.findByText("Saved: the skill “bake” is in the trash for 30 days.")).toBeVisible();
  expect(screen.queryByText(/You find it/)).toBeNull();
});

// The skills of one Heinzel, behind their line in "Inside NAME".
const other = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
/** A skill whose versions are these, the one that counts last. */
const of = (title: string, versions: SkillVersion[], more: Partial<SkillRow> = {}): SkillRow => {
  const now = versions.at(-1) ?? null;
  const name = title.toLowerCase().replaceAll(" ", "-");
  return row({
    ...{ name, title, description: `${title}. Use it when asked.`, made: versions[0] ?? null, now },
    ...(now && { by: now.by, at: now.at, version: now.number }),
    ...more,
  });
};
const mine = (title: string, days = 30, more: Partial<SkillRow> = {}) => of(title, [told(1, pip, "Pip", days)], more);
const user = (more: Partial<SkillUser> = {}): SkillUser => ({
  ...{ heinzel: pip, name: "Pip", times: 0, last: null, jobs: [], off: false, well: 0, wrong: 0 },
  ...more,
});
const card = (did: "new" | "change" | "retire", name: string): HeinzelAsk =>
  ask({
    ...{ ask_id: `ask-${name}`, access: null },
    skill: {
      ...{ did, name, new_name: "", description: "The secret of the card.", text: "1. Look.", files: {}, needs: [] },
      ...{ was_description: "", was_text: "", was_files: {}, saw: "", runs: [] },
    },
  });

function line(answers: List | Record<string, unknown>, more: { asks?: HeinzelAsk[]; newest?: string } = {}) {
  const api = mockApi("skills" in answers ? { "/api/heinzel/skills": answers } : answers);
  const left = vi.fn();
  const props = {
    ...{ sessionId: pip, name: "Pip", jobs: heinzelJobs({ asks: more.asks ?? [] }), opened: false },
    newest: more.newest ?? "m1",
    leave: (go: () => void) => () => {
      left();
      go();
    },
  };
  const page = renderPage(
    <ul>
      <SkillsLine {...props} />
    </ul>,
  );
  return { ...api, ...page, left };
}
const SAYS = { sessionId: pip, name: "Pip", jobs: heinzelJobs(), opened: false, leave: (go: () => void) => go };
/** The line in a chat in which one more message can be said. */
function Chat() {
  const [newest, setNewest] = useState("m1");
  return (
    <ul>
      <SkillsLine {...SAYS} newest={newest} />
      <li>
        <button type="button" onClick={() => setNewest("m2")}>
          Say something
        </button>
      </li>
    </ul>
  );
}
/** The closed line, once hz has answered. */
const closed = () => screen.findByRole("button", { name: /^(Pip (can|has)|Pip's|All skills are).*skill/ });
async function unfold(title?: string) {
  await waitFor(async () => expect(await closed()).not.toHaveTextContent("…"));
  await userEvent.click(await closed());
  if (title) await userEvent.click(screen.getByRole("button", { name: new RegExp(`^${title}`), expanded: false }));
}
const written = () =>
  (
    JSON.parse(
      sessionStorage.getItem(`${DRAFT_PREFIX}${pip}`) ?? localStorage.getItem(`${DRAFT_PREFIX}${pip}`) ?? "{}",
    ) as { text?: string }
  ).text;
beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

describe("the closed line of a Heinzel's skills", () => {
  const off = { users: [user({ off: true })] };
  const theirs = of("Greet", [told(1, other, "Nele", 30)]);
  const plugin = row({ name: "sort", title: "Sort", comes_with: "larch", at: null });
  it.each<[string, SkillRow[], HeinzelAsk[]]>([
    ["Pip has no skill yet", [], []],
    ["Pip can use 1 skill: Bake", [mine("Bake")], []],
    ["Pip can use 2 skills", [theirs, plugin], []],
    ["Pip can use 3 skills and wrote 1 of them", [theirs, plugin, mine("Bake")], []],
    ["Pip can use 1 skill: Greet", [theirs, mine("Bake", 30, off)], []],
    ["All skills are switched off for Pip", [mine("Bake", 1, off)], []],
    // What waits comes before what is new, and what is new before what was changed.
    ["Pip can use 1 skill: Bake · 1 waits for your yes", [mine("Bake", 1)], [card("new", "greet")]],
    ["Pip has no skill yet · 2 wait for your yes", [row({ name: "pack", state: "waits" })], [card("new", "greet")]],
    [
      "Pip can use 2 skills and wrote 2 of them · new yesterday: Bake",
      [mine("Bake", 1), of("Pack", [told(1, pip, "Pip", 30), told(2, pip, "Pip", 0)])],
      [],
    ],
    [
      "Pip can use 1 skill: Pack · changed yesterday",
      [of("Pack", [told(1, pip, "Pip", 30), told(2, other, "Nele", 1)])],
      [],
    ],
    // The only one is named once.
    ["Pip can use 1 skill: Bake · new yesterday", [mine("Bake", 1)], []],
    // Only for a week, and only what a Heinzel wrote.
    ["Pip can use 1 skill: Bake", [mine("Bake", 7.1)], []],
    ["Pip can use 1 skill: Bake", [of("Bake", [told(1, null, "", 1)])], []],
    ["Pip can use 1 skill: Bake", [of("Bake", [told(1, pip, "Pip", 30), told(2, null, "", 1)])], []],
  ])("says: %s", async (says, skills, asks) => {
    line(list(...skills), { asks });
    expect(await screen.findByRole("button", { name: says })).toBeVisible();
  });

  it("asks hz for this Heinzel's, and counts a card and a folder of the same name once", async () => {
    const asks = [card("change", "bake"), { ...card("new", "greet"), state: "no" as HeinzelAsk["state"] }];
    const { calls } = line(list(row({ name: "bake", title: "Bake", state: "waits" })), { asks });
    expect(await screen.findByRole("button", { name: /· 1 waits for your yes$/ })).toBeVisible();
    const [read] = calls.filter((one) => one.url.includes("/heinzel/skills"));
    expect(new URL(read?.url ?? "").searchParams.get("heinzel")).toBe(pip);
  });

  it("never says that there is none while hz is asked, or when it can't answer, and tries again", async () => {
    let answer: (value: unknown) => void = () => {};
    let next: unknown = new Promise((resolve) => {
      answer = resolve;
    });
    line({ "/api/heinzel/skills": () => next });
    expect(await screen.findByRole("button", { name: "Pip's skills…" })).toBeVisible();
    next = list();
    await act(async () => answer({ status: 500, body: { error: "It broke" } }));
    await userEvent.click(await screen.findByRole("button", { name: "Pip's skills can't be read now" }));
    expect(screen.queryByText(/no skill yet/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: "Pip has no skill yet" })).toBeVisible();
  });

  it("is read again after a press and with a new message, and keeps what it said meanwhile", () => {
    // Every press reads all lists again; the key of this one stands below them.
    expect(keys.heinzel.skills.of(pip, "m2").slice(0, 3)).toEqual([...keys.heinzel.skills.lists]);
    expect(keys.heinzel.skills.of(pip, "m2")).not.toEqual(keys.heinzel.skills.of(pip, "m1"));
  });
});

describe("the open skills of a Heinzel", () => {
  const group = (name: string) => screen.getByRole("region", { name });

  it("groups them by who made them, whoever changed them since, and tells two Heinzels of one name apart", async () => {
    const { container } = line(
      list(
        of("Bake", [told(1, pip, "Pip", 30), told(2, null, "", 1)]),
        of("Greet", [told(1, other, "Pip", 2)]),
        of("Pack", [told(1, null, "", 30), told(2, pip, "Pip", 20)]),
        mine("Brought", 30, { source: "a folder" }),
      ),
    );
    await unfold();
    expect(group("Written by Pip")).toHaveTextContent(/^Written by PipBake.*changed by you yesterday$/);
    expect(group("Written by other Heinzels")).toHaveTextContent(/Greet.*by Pip · new on /);
    expect(group("Written by you")).toHaveTextContent("not used yet");
    expect(group("From elsewhere")).toHaveTextContent("Brought in from a folder · not used yet");
    await expectAccessible(container);
  });

  it("leads a card to the chat and a folder to its page, tells neither twice, and has no switch for them", async () => {
    const { router, left } = line(list(row({ name: "pack", title: "Pack", state: "waits" })), {
      asks: [card("new", "greet"), card("change", "bake"), card("retire", "sort")],
    });
    await unfold();
    const waits = group("Waits for your yes");
    for (const says of ["New: Greet", "Change: Bake", "To the trash: Sort", "Pack lies in your Skills folder"])
      expect(within(waits).getByText(says)).toBeVisible();
    expect(screen.queryByText(/The secret of the card/)).toBeNull();
    expect(screen.queryByRole("switch")).toBeNull();
    const [first] = within(waits).getAllByRole("button", { name: "Answer in the chat" });
    await userEvent.click(first as HTMLElement);
    expect(router.state.location.search).toBe(`?chat=${pip}`);
    expect(left).toHaveBeenCalledTimes(1);
    await userEvent.click(within(waits).getByRole("button", { name: "Read it first" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/heinzel/skill/pack"));
    expect(left).toHaveBeenCalledTimes(2);
  });

  it("only shows what a plugin or the person's own folder brings", async () => {
    const used = { users: [user({ times: 4 })] };
    line(
      list(
        row({ name: "sort", title: "Sort", comes_with: "larch", ...used }),
        row({ name: "fold", title: "Fold", comes_with: "personal", ...used }),
      ),
    );
    await unfold("Sort");
    expect(group("From elsewhere")).toHaveTextContent("Comes with larch. Only to read.");
    expect(group("From elsewhere")).toHaveTextContent("From your own skill folder. Only to read.");
    expect(screen.queryByText(/used/)).toBeNull();
    expect(screen.queryByRole("switch")).toBeNull();
    expect(screen.queryByRole("button", { name: "Put in the trash" })).toBeNull();
  });

  it("opens a row in place, and its switch turns it off for this Heinzel alone", async () => {
    let users = [user({ times: 3, last: ago(30), well: 2, wrong: 1 })];
    const { calls, router, container, left } = line({
      "/api/heinzel/skills": () => list(mine("Bake", 30, { users, times: 99 })),
      "/api/heinzel/skill-switch": () => {
        users = [user({ off: true })];
        return skill();
      },
    });
    await unfold();
    const bake = screen.getByRole("button", { name: /^Bake.*used 3 times, last on / });
    await userEvent.click(bake);
    expect(bake).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("Pip used it 3 times. In its jobs 2 went well, 1 went wrong.")).toBeVisible();
    await expectAccessible(container);
    expect(router.state.location.pathname).toBe(`/heinzel/${pip}`);
    expect(left).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("switch", { name: "Bake" }));
    expect(await screen.findByText("Off for Pip")).toBeVisible();
    const [press] = posted(calls, "/heinzel/skill-switch");
    expect(await press?.json()).toEqual({ name: "bake", heinzel: pip, on: false });
  });

  it.each([
    ["asked", false, "You asked for it."],
    ["asked", true, "You asked for it and said yes."],
    ["own", false, "Pip's own idea."],
    ["own", true, "Pip's own idea, with your yes."],
    ["night", true, "An idea from the night, with your yes."],
  ] as const)("says who wrote it, why, and whose idea it was: %s, %s", async (how, yes, says) => {
    line(list(of("Bake", [{ ...told(1, pip, "Pip", 1), why: "The dough was too wet", how, yes }])));
    await unfold("Bake");
    expect(screen.getByText(/^Pip wrote it yesterday at /)).toBeVisible();
    expect(screen.getByText(`Reason: The dough was too wet. ${says}`)).toBeVisible();
  });

  it("guesses nothing: no reason, no idea and no place where hz noted none", async () => {
    line(list(of("Bake", [told(1, pip, "Pip", 30), { ...told(2, null, "", 1), session: pip }])));
    await unfold("Bake");
    expect(screen.getByText(/^Pip wrote it on /)).toBeVisible();
    expect(screen.getByText(/^You changed it yesterday at /)).toBeVisible();
    expect(screen.queryByText(/Reason|idea|asked for it|said it|'s chat|used it/)).toBeNull();
  });

  it("leads to the place in the chat where it was said, in this one or in another Heinzel's", async () => {
    const at = (session: string, cursor: string) => ({ session, cursor, yours: true });
    const { router, left } = line(
      list(
        of("Bake", [{ ...told(1, pip, "Pip", 30), ...at(pip, "m4") }, told(2, null, "", 20)]),
        of("Greet", [
          { ...told(1, pip, "Pip", 30), ...at(pip, "m5") },
          { ...told(2, other, "Nele", 20), ...at(other, "m7") },
        ]),
      ),
    );
    await unfold("Bake");
    await userEvent.click(screen.getByRole("button", { name: "Where you said it" }));
    expect(router.state.location.state).toMatchObject({ conversationJump: { sessionId: pip, cursor: "m4" } });
    await userEvent.click(screen.getByRole("button", { name: /^Greet/ }));
    await userEvent.click(screen.getByRole("button", { name: "In Nele's chat" }));
    expect(router.state.location.state).toMatchObject({ conversationJump: { sessionId: other, cursor: "m7" } });
    expect(left).toHaveBeenCalledTimes(2);
  });

  it("does not say that the person said it where hz has only the answer or the report of a run", async () => {
    const place = { session: pip, cursor: "m4", yours: false };
    const { router } = line(list(of("Bake", [{ ...told(1, pip, "Pip", 30), ...place }])));
    await unfold("Bake");
    expect(screen.queryByText(/said/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Where it came from" }));
    expect(router.state.location.state).toMatchObject({ conversationJump: { sessionId: pip, cursor: "m4" } });
  });

  it("has no undo once only the first version is left, and keeps the keyboard in the row", async () => {
    const [first, second] = [told(1, pip, "Pip", 30), told(2, pip, "Pip", 20)];
    const third = { ...told(3, null, "", 0), what: "undone", undoes: 2 };
    let versions = [first, second];
    line({
      "/api/heinzel/skills": () => list(of("Bake", versions)),
      "/api/heinzel/skill-undo": () => {
        versions = [first, second, third];
        return skill({ name: "bake", version: 3, now: third, made: first, versions: [third, second, first] });
      },
    });
    await unfold("Bake");
    await userEvent.click(screen.getByRole("button", { name: "Undo the last change" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Undo the last change" })).toBeNull());
    await waitFor(() => expect(screen.getByRole("button", { name: /^Bake/ })).toHaveFocus());
    expect(screen.getByRole("button", { name: "Put in the trash" })).toBeVisible();
    cleanup();
    line(list(of("Bake", versions)));
    await unfold("Bake");
    expect(screen.queryByRole("button", { name: "Undo the last change" })).toBeNull();
  });

  it("says so when an undo ends in the trash, with the way back, and keeps the keyboard in the row", async () => {
    // 4 was taken back, and 3 had taken back 2: the list tells only the first and the newest.
    const versions = [told(1, pip, "Pip", 30), { ...told(5, null, "", 0), what: "undone", undoes: 4 }];
    let there = true;
    line({
      "/api/heinzel/skills": () => (there ? list(of("Bake", versions)) : list()),
      "/api/heinzel/skill-undo": () => {
        there = false;
        return skill({ name: "bake", state: "retired", version: 5 });
      },
    });
    await unfold("Bake");
    await userEvent.click(screen.getByRole("button", { name: "Undo the last change" }));
    expect(await screen.findByText("In the trash.")).toBeVisible();
    expect(await screen.findByRole("button", { name: "Pip has no skill yet" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Bring it back" })).toBeVisible();
    await waitFor(() => expect(screen.getByRole("button", { name: /^Bake/ })).toHaveFocus());
  });

  it("has one row, under the old name and with the keyboard, after an undo that takes back a new name", async () => {
    const [bake, cook] = [told(1, pip, "Pip", 30), told(2, pip, "Pip", 20)];
    const third = { ...told(3, null, "", 0), what: "undone", undoes: 2 };
    let now = of("Cook", [bake, cook]);
    line({
      "/api/heinzel/skills": () => list(now),
      "/api/heinzel/skill-undo": () => {
        now = of("Bake", [bake, third]);
        return skill({ ...now, versions: [third, cook, bake] });
      },
    });
    await unfold("Cook");
    await userEvent.click(screen.getByRole("button", { name: "Undo the last change" }));
    expect(await screen.findByRole("button", { name: "Pip can use 1 skill: Bake" })).toBeVisible();
    expect(screen.getAllByRole("switch")).toEqual([screen.getByRole("switch", { name: "Bake" })]);
    expect(screen.queryByRole("button", { name: /^Cook/ })).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: /^Bake/ })).toHaveFocus());
  });

  it("goes by a list read after the press, whatever a chat or another window did since", async () => {
    const [first, second] = [told(1, pip, "Pip", 30), told(2, pip, "Pip", 20)];
    const third = { ...told(3, null, "", 0), what: "undone", undoes: 2 };
    let skills = [of("Bake", [first, second]), mine("Greet")];
    const answer = (more: Partial<Skill>) => skill({ name: "bake", versions: [third, second, first], ...more });
    const { client } = line({
      "/api/heinzel/skills": () => list(...skills),
      "/api/heinzel/skill-undo": () => {
        skills = [of("Bake", [first, third]), mine("Greet")];
        return answer({ version: 3, now: third, made: first });
      },
      "/api/heinzel/skill-retire": () => {
        skills = [mine("Greet")];
        return answer({ state: "retired" });
      },
      "/api/heinzel/skill-bring-back": () => {
        skills = [of("Bake", [first, third]), mine("Greet")];
        return answer({ version: 3 });
      },
    });
    const elsewhere = async (...now: SkillRow[]) => {
      skills = now;
      await act(() => client.invalidateQueries({ queryKey: keys.heinzel.skills.lists }));
    };
    const gone = () => waitFor(() => expect(screen.queryByRole("button", { name: /^Bake/ })).toBeNull());
    const two = () => screen.findByRole("button", { name: /^Pip can use 2 skills/ });
    const one = () => screen.findByRole("button", { name: "Pip can use 1 skill: Greet" });
    const back = of("Bake", [first, third]);
    // Undone here, then put in the trash elsewhere.
    await unfold("Bake");
    await userEvent.click(screen.getByRole("button", { name: "Undo the last change" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Undo the last change" })).toBeNull());
    await elsewhere(mine("Greet"));
    await gone();
    // Brought back here, then put in the trash elsewhere.
    await elsewhere(back, mine("Greet"));
    await userEvent.click(await screen.findByRole("button", { name: /^Bake/ }));
    await userEvent.click(screen.getByRole("button", { name: "Put in the trash" }));
    await one();
    await userEvent.click(await screen.findByRole("button", { name: "Bring it back" }));
    await two();
    await elsewhere(mine("Greet"));
    await gone();
    // Put in the trash here, then brought back elsewhere.
    await elsewhere(back, mine("Greet"));
    await userEvent.click(await screen.findByRole("button", { name: /^Bake/ }));
    await userEvent.click(screen.getByRole("button", { name: "Put in the trash" }));
    await one();
    expect(screen.getByText("In the trash.")).toBeVisible();
    await elsewhere(back, mine("Greet"));
    await waitFor(() => expect(screen.queryByText("In the trash.")).toBeNull());
    expect(screen.getByRole("switch", { name: "Bake" })).toBeVisible();
  });

  it("shows no skill as alive that was put in the trash while a new message had the list read for the first time", async () => {
    const before = list(mine("Bake"));
    let now = before;
    let late = (_: List) => {};
    let hangs = false;
    const { calls } = mockApi({
      "/api/heinzel/skills": () => {
        if (!hangs) return now;
        hangs = false;
        return new Promise<List>((resolve) => {
          late = resolve;
        });
      },
      "/api/heinzel/skill-retire": () => {
        now = list();
        return skill({ name: "bake", state: "retired" });
      },
    });
    renderPage(<Chat />);
    await unfold("Bake");
    hangs = true;
    await userEvent.click(screen.getByRole("button", { name: "Say something" }));
    await userEvent.click(screen.getByRole("button", { name: "Put in the trash" }));
    expect(await screen.findByText("In the trash.")).toBeVisible();
    await act(async () => late(before));
    await screen.findByRole("button", { name: "Pip has no skill yet" });
    expect(screen.getByText("In the trash.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Bring it back" })).toBeVisible();
    expect(screen.queryByRole("switch")).toBeNull();
    expect(calls.filter((one) => one.url.includes("/heinzel/skills"))).toHaveLength(3);
  });

  it("keeps the way back where the person's own folder has one of the same name", async () => {
    const own = row({ name: "bake", title: "Bake", comes_with: "personal", at: null });
    let there = true;
    line({
      // hz's own one hides the other while it counts.
      "/api/heinzel/skills": () => list(there ? mine("Bake") : own),
      "/api/heinzel/skill-retire": () => {
        there = false;
        return skill({ name: "bake", state: "retired" });
      },
    });
    await unfold("Bake");
    await userEvent.click(screen.getByRole("button", { name: "Put in the trash" }));
    expect(await screen.findByText(/From your own skill folder/)).toBeVisible();
    expect(screen.getByText("In the trash.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Bring it back" })).toBeVisible();
  });

  it("takes back the version on the screen, and shows why hz refused", async () => {
    const { calls } = line({
      "/api/heinzel/skills": list(of("Bake", [told(1, pip, "Pip", 30), told(2, pip, "Pip", 20)]), mine("Greet")),
      "/api/heinzel/skill-undo": { status: 409, body: { error: "Another version counts by now" } },
    });
    await unfold("Bake");
    await userEvent.click(screen.getByRole("button", { name: "Undo the last change" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Another version counts by now.");
    // Below the press, where one looks: the row can be longer than a phone.
    const undo = screen.getByRole("button", { name: "Undo the last change" });
    expect(undo.compareDocumentPosition(screen.getByRole("alert"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    const [press] = posted(calls, "/heinzel/skill-undo");
    expect(await press?.json()).toEqual({ name: "bake", version: 2 });
    await userEvent.click(screen.getByRole("button", { name: /^Greet/ }));
    expect(screen.getAllByRole("button", { name: "Undo the last change" })).toHaveLength(1); // Greet has one version
  });

  it("puts one into the trash and brings it back in its place", async () => {
    let there = true;
    const { calls } = line({
      "/api/heinzel/skills": () => (there ? list(mine("Bake")) : list()),
      "/api/heinzel/skill-retire": () => {
        there = false;
        return skill({ name: "bake", state: "retired" });
      },
      "/api/heinzel/skill-bring-back": () => {
        there = true;
        return skill({ name: "bake" });
      },
    });
    await unfold("Bake");
    expect(screen.getByText("Then no Heinzel has it. It can come back for 30 days.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Put in the trash" }));
    expect(await screen.findByText("In the trash.")).toBeVisible();
    expect(await screen.findByRole("button", { name: "Pip has no skill yet" })).toBeVisible();
    expect(screen.queryByRole("switch")).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: /^Bake/ })).toHaveFocus());
    await userEvent.click(screen.getByRole("button", { name: "Bring it back" }));
    expect(await screen.findByRole("button", { name: "Pip can use 1 skill: Bake" })).toBeVisible();
    expect(screen.getByRole("switch", { name: "Bake" })).toBeVisible();
    expect(screen.queryByText("In the trash.")).toBeNull();
    expect(posted(calls, "/heinzel/skill-bring-back")).toHaveLength(1);
  });

  it("reads and changes one by ways out that make room first, and sends nothing", async () => {
    const { calls, router, left } = line(list(mine("Bake")));
    await unfold("Bake");
    await userEvent.click(screen.getByRole("button", { name: "Change it in the chat" }));
    expect(written()).toBe("Change the skill “Bake”: ");
    expect(router.state.location.search).toBe(`?chat=${pip}`);
    await userEvent.click(screen.getByRole("button", { name: "Read and edit" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/heinzel/skill/bake"));
    expect(left).toHaveBeenCalledTimes(2);
    expect(calls.filter((one) => one.method === "POST")).toEqual([]);
  });

  it("starts one in the chat's field, and leads to all of them", async () => {
    const { calls, router, left, container } = line({ ...list(), learns: "on" });
    await unfold();
    expect(
      screen.getByText(/^A skill is how something is done, step by step\. Do something with Pip once/),
    ).toBeVisible();
    expect(screen.getByText(/^When you correct Pip or show it how/)).toBeVisible();
    await expectAccessible(container);
    await userEvent.click(screen.getByRole("button", { name: "Make one in the chat" }));
    expect(written()).toBe("Make a skill of how we do this: ");
    await userEvent.click(screen.getByRole("button", { name: "All skills" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/heinzel/skills"));
    expect(left).toHaveBeenCalledTimes(2);
    expect(calls.filter((one) => one.method === "POST")).toEqual([]);
  });

  it("says at the foot when it makes none by itself, with the way back, also where there are skills", async () => {
    const { left } = line({ ...list(mine("Bake")), learns: "told" });
    await unfold();
    expect(screen.getByText("Pip writes none by itself: you said so in the chat.")).toBeVisible();
    expect(screen.queryByText(/^A skill is how/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Allow it again" }));
    expect(written()).toBe("You may make skills by yourself again.");
    expect(left).toHaveBeenCalledTimes(1);
    cleanup();
    const second = line({ ...list(mine("Bake")), learns: "off" });
    await unfold();
    expect(screen.getByText("Skills made without asking are switched off for all Heinzels.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Open Settings" }));
    expect(second.router.state.location.search).toBe("?settings=heinzels");
    expect(second.left).toHaveBeenCalledTimes(1);
    cleanup();
    line(list(mine("Bake")));
    await unfold();
    expect(screen.queryByText(/by itself|without asking/)).toBeNull();
  });

  it("does with an older hz, which tells neither the maker nor what it learns by", async () => {
    const plain = { name: "Pip", times: 2, last: null, jobs: [], off: false, heinzel: pip };
    const { calls } = line({
      // What is undefined is not in the answer at all.
      "/api/heinzel/skills": {
        ...{ folder: "/made-up/Skills", problems: [], learns: undefined },
        skills: [
          { ...row({ name: "bake", title: "Bake", version: 1 }), users: [plain], made: undefined, now: undefined },
          { ...row({ name: "greet", title: "Greet", version: 2 }), made: undefined, now: undefined },
        ],
      },
      "/api/heinzel/skill-undo": skill(),
    });
    await unfold("Greet");
    expect(await closed()).toHaveTextContent("Pip can use 2 skills and wrote 1 of them");
    expect(group("Written by Pip")).toHaveTextContent(/Bake.*used 2 times$/);
    // Its last writer is known, its maker is not.
    expect(group("Other skills")).toHaveTextContent("Greet");
    expect(screen.getByText(/^Pip changed it on /)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Undo the last change" }));
    // It refuses a body that names a version.
    await waitFor(() => expect(posted(calls, "/heinzel/skill-undo")).toHaveLength(1));
    const [press] = posted(calls, "/heinzel/skill-undo");
    expect(await press?.json()).toEqual({ name: "greet" });
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

it("says which Mac a skill came from, and that nobody here uses it before the yes", async () => {
  open("/heinzel/skill/water-the-plants", {
    "/api/heinzel/skill": skill({ state: "waits", workspace: "the Mini" }),
  });
  expect(await screen.findByText("Came from the Mini")).toBeVisible();
  expect(screen.getByText(/It came from the Mini\. No Heinzel on this Mac uses it before your yes/)).toBeVisible();
});

it.each([
  [1, "This skill was deleted on the Mini. Should it go here too?", "Put it in the trash", ["water-the-plants"]],
  [
    2,
    "These skills were deleted on the Mini. Should they go here too?",
    "Put them in the trash",
    ["water-the-plants", "bread"],
  ],
] as const)(
  "asks before %i that went on another Mac goes here, and sends what was shown",
  async (count, words, go, names) => {
    const gone = [row({ leaving: "the Mini" }), row({ name: "bread", title: "Bread", leaving: "the Mini" })];
    const { calls, container } = open("/heinzel/skills", {
      "/api/heinzel/skills": list(...gone.slice(0, count), row({ name: "greet", title: "Greet" })),
      "/api/heinzel/skill-deleted-there": list(),
    });
    expect(await screen.findByText(words)).toBeVisible();
    await expectAccessible(container);
    expect(screen.getByRole("button", { name: count === 1 ? "Keep it" : "Keep them" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: go }));
    await waitFor(() => expect(posted(calls, "/heinzel/skill-deleted-there")).toHaveLength(1));
    const [press] = posted(calls, "/heinzel/skill-deleted-there");
    expect(await press?.json()).toEqual({ names, keep: false });
  },
);
