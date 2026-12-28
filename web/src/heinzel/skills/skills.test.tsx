// The skills of your Heinzels: the list, one of them, one brought in, and the question about one. Made-up data only.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { JobAsks } from "@/heinzel/jobs/JobAsks";
import { posted, renderPage } from "@/test/heinzelPage";
import { ask, heinzelJobs, pip } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { HeinzelSkills } from "./HeinzelSkills";
import type { HeinzelSkills as List, Skill, SkillRow } from "./queries";
import { SkillPage } from "./SkillPage";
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

const list = (...skills: SkillRow[]): List => ({ skills, folder: "/made-up/Skills", problems: [] });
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

it("says how to get a first one", async () => {
  open("/heinzel/skills", { "/api/heinzel/skills": list() });
  expect(await screen.findByText(/Remember how we did this as a skill/)).toBeVisible();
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
  const off = { heinzel: pip, name: "Pip", times: 0, last: null, jobs: [], off: true };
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
      now = heinzelJobs();
      return now;
    },
  });
  renderPage(<JobAsks sessionId={pip} name="Pip" look={{}} />);
  const card = await screen.findByRole("region", { name: "Should I write down a new skill: Water the plants?" });
  expect(card).toHaveTextContent("1. Look. 2. Water.");
  expect(card).toHaveTextContent("A skill gives no right");
  await userEvent.click(within(card).getByRole("button", { name: "Yes" }));
  expect(await screen.findByText("Done. You find it on the page Skills.")).toBeVisible();
});

it("says on a Heinzel's page what each skill is for and when it last used it, and switches one off for it", async () => {
  const off = (now: boolean) =>
    row({ users: [{ heinzel: pip, name: "Pip", off: now, last: "2026-03-04T07:00:00Z", times: 1, jobs: [] }] });
  const { calls } = mockApi({
    "/api/heinzel/skills": list(off(false), row({ name: "greet", title: "Greet", description: "Greet a guest." })),
    "/api/heinzel/skill-switch": off(true),
  });
  renderPage(<HeinzelSkills sessionId={pip} name="Pip" />);
  const [used, never] = await screen.findAllByRole("listitem");
  expect(used).toHaveTextContent(/Use it when they are dry\.Last used /);
  expect(never).toHaveTextContent("Greet a guest.");
  expect(never).not.toHaveTextContent("Last used");
  await userEvent.click(within(used as HTMLElement).getByRole("switch", { name: "Water the plants" }));
  await waitFor(() => expect(posted(calls, "/heinzel/skill-switch")).toHaveLength(1));
  const [press] = posted(calls, "/heinzel/skill-switch");
  expect(await press?.json()).toEqual({ name: "water-the-plants", heinzel: pip, on: false });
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
