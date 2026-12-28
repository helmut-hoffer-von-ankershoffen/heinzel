// The cards of Today come along with a pull: away as their X does, with the same way back, or back to their place where
// something waits for an answer. The hand itself is tested in lib/pullAway.test.ts and, for real, in e2e/cards-follow.mjs.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { FIXTURES } from "@/calendar/fixtures";
import { base } from "@/test/chat";
import { doctor } from "@/test/fixtures";
import { ask, heinzelJobs, pip } from "@/test/jobs";
import { ownComputer } from "@/test/ownComputer";
import { hand, sized } from "@/test/pulled";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

beforeEach(() => {
  ownComputer();
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query.includes("reduced-motion"),
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
});
afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

const TITLE = doctor.headline?.title ?? "";
const DETAIL = doctor.headline?.detail ?? "";
const cardOf = async (words: string) => {
  const card = (await screen.findByText(words)).closest("li") as HTMLElement;
  sized(card, { offsetWidth: 300 });
  return card;
};
const undo = async () => {
  const lines = await waitFor(() => {
    const found = screen.getAllByRole("status").filter((line) => line.textContent?.includes("Hidden."));
    if (found.length === 0) throw new Error("no line yet");
    return found;
  });
  expect(lines).toHaveLength(1);
  return within(lines[0] as HTMLElement).getByRole("button", { name: "Undo" });
};

const widget = {
  id: "made:garden",
  module: "made",
  plugin: null,
  order: 1,
  refresh: 300,
  slots: { today: true },
  problem: null,
  widget: { kind: "card", title: "The garden", body: "The plums are ripe" },
};

it("goes away by a pull as by its X, and Undo brings it back", async () => {
  mockApi(base);
  renderAt("/");
  const { pull } = hand();
  await cardOf(DETAIL);
  pull(screen.getByText(DETAIL), 60);
  expect(screen.getByRole("heading", { name: TITLE })).toBeInTheDocument();
  pull(screen.getByText(DETAIL), 160);
  await waitFor(() => expect(screen.queryByRole("heading", { name: TITLE })).not.toBeInTheDocument());
  await userEvent.click(await undo());
  expect(await screen.findByRole("heading", { name: TITLE })).toBeInTheDocument();
  expect(JSON.parse(localStorage.getItem("hz.today.dismissed") ?? "[]")).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: `Dismiss ${TITLE}` }));
  await undo();
});

it("puts the keyboard on the page after the X of hz's own card, never on nothing", async () => {
  mockApi(base);
  renderAt("/");
  const card = await cardOf(DETAIL);
  within(card)
    .getByRole("button", { name: `Dismiss ${TITLE}` })
    .focus();
  await userEvent.keyboard("{Enter}");
  await waitFor(() => expect(card).not.toBeInTheDocument());
  await waitFor(() => expect(screen.getByRole("main")).toContainElement(document.activeElement as HTMLElement));
});

it("brings back every notice that went while the line shows, the newest first", async () => {
  const at = new Date().toISOString();
  const notice = (id: string, title: string) => ({
    ...{ id, kind: "failed", title, body: `${title}, twice.`, route: "/doctor", command: "hz system doctor", key: id },
    ...{ urgent: false, at, due: at, popup: true, held: null, delivered_by: null, delivered_at: null },
  });
  const [first, second] = ["The backup failed", "The sync failed"];
  mockApi({ ...base, "/api/system/notify/list": { notices: [notice("n1", first), notice("n2", second)] } });
  renderAt("/");
  const { pull } = hand();
  for (const title of [first, second]) {
    await cardOf(`${title}, twice.`);
    pull(screen.getByText(`${title}, twice.`), -160);
    await waitFor(() => expect(screen.queryByText(`${title}, twice.`)).not.toBeInTheDocument());
  }
  await userEvent.click(await undo());
  expect(await screen.findByText(`${second}, twice.`)).toBeInTheDocument();
  expect(screen.queryByText(`${first}, twice.`)).not.toBeInTheDocument();
  await userEvent.click(await undo());
  expect(await screen.findByText(`${first}, twice.`)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument();
});

it("hides a module's card by a pull, and says so on one line however many went", async () => {
  let shown = true;
  const { calls } = mockApi({
    ...base,
    "/api/system/ui/widgets": () => (shown ? [widget] : []),
    "/api/system/ui/list": [],
    "/api/system/ui/hide": () => {
      shown = false;
      return [];
    },
  });
  renderAt("/");
  const { pull } = hand();
  await cardOf(DETAIL);
  await cardOf("The plums are ripe");
  pull(screen.getByText(DETAIL), -160);
  await undo();
  pull(screen.getByText("The plums are ripe"), -160, 0, { kind: "mouse" });
  await waitFor(() => expect(screen.queryByText("The plums are ripe")).not.toBeInTheDocument());
  const asked = calls.map((call) => new URL(call.url)).filter(({ pathname }) => pathname === "/api/system/ui/hide");
  expect(asked.map(({ searchParams }) => searchParams.get("item"))).toEqual(["made:garden"]);
  await waitFor(async () => expect(await undo()).toBeInTheDocument());
});

it("brings a question and a card without an X back, whatever the pull", async () => {
  const { calls } = mockApi({
    ...base,
    "/api/org/meetings": FIXTURES["now-on-time-then"],
    "/api/heinzel/sessions": {
      sessions: [{ session_id: pip, name: "Pip", state: "awake", waiting_count: 1, last_seq: 1, updated_at: "" }],
    },
    "/api/heinzel/jobs": heinzelJobs({ asks: [ask()] }),
  });
  renderAt("/");
  const { pull } = hand();
  const today = within(await screen.findByRole("main"));
  const question = await today.findByRole("region", { name: "Pip asks for more access" });
  const meeting = (await today.findByRole("region", { name: /^Now/ })).closest("li") as HTMLElement;
  for (const part of [question, meeting]) {
    const card = part.closest<HTMLElement>("[data-pulls]");
    expect(card).toHaveAttribute("data-pulls", "back");
    pull(part, -400, 0, { held: () => expect(card?.style.transform).toBe("translateX(-400px)") });
    expect(card?.style.transform).toBe("");
    pull(part, -400, 0, { kind: "mouse", held: () => expect(card?.style.transform).toBe("") }); // it marks the words
    expect(part).toBeInTheDocument();
  }
  expect(calls.filter(({ method, url }) => method === "POST" && url.includes("answer-ask"))).toEqual([]);
});
