import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { expectAccessible, mockApi } from "@/test/render";
import { FIXTURES } from "./fixtures";
import { MeetingCards } from "./MeetingCards";
import { MeetingTile } from "./MeetingTile";

const NEXT = FIXTURES.next as unknown as { now: string };
const NOW = Date.parse(NEXT.now) / 1000;
const link = "https://meet.example.com/x";
const base = {
  start: NOW + 480,
  end: NOW + 2280,
  join: link,
  people: 4,
  minutes: 30,
  rev: 0,
  chosen: false,
  aside: false,
};
const choose = { act: "choose", word: "choose" };
const one = {
  ...base,
  id: "aaaaaaaaaaaaaaaa",
  title: "Roadmap sync",
  role: "organise",
  why: "organise",
  choices: [{ act: "join", word: "join", primary: true }, choose],
};
const two = {
  ...base,
  id: "bbbbbbbbbbbbbbbb",
  title: "Budget round",
  role: "optional",
  end: NOW + 4080,
  choices: [{ act: "join", word: "join" }, choose],
};
const asks = { kind: "same", start: base.start, end: two.end, ask: "now", decided: false, options: [one, two] };
const aside = {
  ...two,
  aside: true,
  late: 30,
  rev: 3,
  choices: [
    { act: "decline", word: "decline", tells: true },
    { act: "late", word: "join_late", tells: true },
    { act: "leave", word: "leave" },
    { act: "choose", word: "choose_instead", more: true },
  ],
};
const decided = {
  ...asks,
  ask: null,
  decided: true,
  options: [{ ...one, chosen: true, why: null, choices: [] }, aside],
};

function show(
  extra: Record<string, unknown>,
  answer: unknown = { status: 200, body: { object: null } },
  today = false,
) {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(NEXT.now));
  const api = mockApi({
    "/api/org/meetings": { ...NEXT, ...extra },
    "/api/org/attention-web-act": () => Response.json(answer),
  });
  const view = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      {today ? (
        <ul>
          <MeetingTile onOpen={() => undefined} />
        </ul>
      ) : (
        <MeetingCards variant="window" />
      )}
    </QueryClientProvider>,
  );
  return { ...api, ...view };
}

it("keeps the same overlapping meetings and choices when the Today tile widens", async () => {
  const { calls } = show({ overlap: asks }, undefined, true);
  const card = await screen.findByRole("region", { name: "Which one do you go to?" });
  const tile = card.closest("li") as HTMLElement;
  const control = within(tile).getByRole("button", { name: "Use two columns for Calendar" });
  expect(tile).toHaveAttribute("data-size", "small");
  const count = calls.length;
  await userEvent.setup().click(control);
  expect(tile).toHaveAttribute("data-size", "medium");
  expect(screen.getByRole("region", { name: "Which one do you go to?" })).toBe(card);
  expect(within(card).getByRole("button", { name: "Join Roadmap sync" })).toBeInTheDocument();
  expect(within(card).getByRole("button", { name: "Join Budget round" })).toBeInTheDocument();
  expect(calls).toHaveLength(count);
});

const sent = async (api: ReturnType<typeof show>) => {
  const calls = api.calls.filter((request: Request) => request.url.includes("attention-web-act"));
  return Promise.all(calls.map(async (request: Request) => JSON.parse(JSON.parse(await request.clone().text()).body)));
};

beforeEach(() => sessionStorage.setItem("hz.token", "test"));
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("names both meetings with a Join each, the reason of the order, and one filled button", async () => {
  const api = show({ overlap: asks });
  const card = await screen.findByRole("region", { name: "Which one do you go to?" });
  const [first, second] = within(card).getAllByRole("listitem");
  expect(first).toHaveTextContent("First, because you organize it");
  expect(second).toHaveTextContent("Optional");
  expect(second).toHaveTextContent("overlaps 30 min");
  expect(
    within(card)
      .getAllByRole("button", { name: /^Join/ })
      .map((one) => one.getAttribute("aria-label")),
  ).toEqual(["Join Roadmap sync", "Join Budget round"]);
  expect(
    within(card)
      .getAllByRole("button")
      .filter((button) => button.classList.contains("bg-foreground")),
  ).toHaveLength(1);
  await expectAccessible(api.container);
  await userEvent.click(within(second as HTMLElement).getByRole("button", { name: /^I’ll go to this one: / }));
  await waitFor(async () =>
    expect(await sent(api)).toEqual([{ id: two.id, rev: 0, act: "choose", about: base.start }]),
  );
});

it("keeps both meetings inside a card that is narrower than one column", async () => {
  show({ overlap: asks });
  const card = await screen.findByRole("region", { name: "Which one do you go to?" });
  // jsdom lays nothing out: a column may never ask for more than the card has.
  expect(within(card).getByRole("list").className).toContain("minmax(min(15rem,100%),1fr)");
});

it("asks about the other one after the choice and shows what would be sent first", async () => {
  const draft = {
    id: "d-000000000001",
    to: "Ada",
    text: "I'm running 30 min late for Budget round.",
    effect: "message",
  };
  const api = show({ overlap: decided }, { status: 200, body: { object: null, draft } });
  const card = await screen.findByRole("region", { name: "You go to Roadmap sync" });
  const other = within(card).getAllByRole("listitem")[1] as HTMLElement;
  expect(other).toHaveTextContent("Not going");
  await userEvent.click(within(other).getByRole("button", { name: "Tell them I join late…: Budget round" }));
  expect(await within(other).findByText(draft.text)).toBeInTheDocument();
  expect(within(other).queryByRole("radio")).not.toBeInTheDocument();
  await expectAccessible(api.container);
  await userEvent.click(within(other).getByRole("button", { name: "Send" }));
  await waitFor(async () =>
    expect(await sent(api)).toEqual([
      { id: two.id, rev: 3, act: "late", minutes: 30 },
      { id: two.id, rev: 3, act: "approve", draft: draft.id },
    ]),
  );
});

it("keeps one quiet line once all is said, and lets me change my mind", async () => {
  const quiet = { ...aside, choices: [{ act: "choose", word: "choose_instead" }] };
  const api = show({ overlap: { ...decided, options: [decided.options[0], quiet] } });
  expect(await screen.findByText("Not going: Budget round")).toBeInTheDocument();
  expect(screen.queryByRole("region", { name: /You go to/ })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Change" }));
  await userEvent.click(screen.getByRole("button", { name: "I’ll go to this one instead: Budget round" }));
  await waitFor(async () =>
    expect(await sent(api)).toEqual([{ id: two.id, rev: 3, act: "choose", about: base.start }]),
  );
});

it("says later that two meetings start together, without asking", async () => {
  show({ overlap: { ...asks, ask: null } });
  expect(await screen.findByText(/^2 meetings at \d\d:\d\d\.$/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Choose" }));
  expect(screen.getByRole("region", { name: "Which one do you go to?" })).toBeInTheDocument();
});

it("says once why another meeting counts again, what was given back and that there is no break", async () => {
  show({
    notice: { kind: "cancelled", title: "Budget round", was: NOW, instead: "Roadmap sync" },
    saved: { minutes: 7, people: 5, at: NOW },
    long_run: { start: NOW, end: NOW + 7200, title: "Planning" },
  });
  expect(await screen.findByText("Budget round was cancelled. Roadmap sync counts again.")).toBeInTheDocument();
  expect(screen.getByText("7 min back for 5 people.")).toBeInTheDocument();
  expect(screen.getByText(/^No break from .* End Planning 5 min early\?$/)).toBeInTheDocument();
});

it("asks early about a meeting that starts while another runs, and says what each choice means", async () => {
  const later = { ...two, start: base.start + 900, minutes: 15, choices: [choose] };
  const early = { ...one, leave_at: later.start, why: null, choices: [choose] };
  const api = show({ overlap: { ...asks, kind: "partly", ask: "quiet", start: later.start, options: [early, later] } });
  const card = await screen.findByRole("region", { name: /^These overlap from \d\d:\d\d\. Which one do you go to\?$/ });
  const [first] = within(card).getAllByRole("listitem");
  expect(first).toHaveTextContent(/Leave it at \d\d:\d\d, or stay until \d\d:\d\d/);
  await expectAccessible(api.container);
  await userEvent.click(within(first as HTMLElement).getByRole("button", { name: /^I’ll go to this one: / }));
  await waitFor(async () =>
    expect(await sent(api)).toEqual([{ id: one.id, rev: 0, act: "choose", about: later.start }]),
  );
});

it("keeps the focus on the card after a choice", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(NEXT.now));
  let answered: unknown = { ...NEXT, overlap: asks };
  mockApi({
    "/api/org/meetings": () => Response.json(answered),
    "/api/org/attention-web-act": () => {
      const all = { ...aside, choices: [{ act: "choose", word: "choose_instead" }] };
      answered = {
        ...NEXT,
        overlap: JSON.stringify(answered).includes("leave")
          ? { ...decided, options: [decided.options[0], all] }
          : decided,
      };
      return Response.json({ status: 200, body: { object: null } });
    },
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MeetingCards variant="window" />
    </QueryClientProvider>,
  );
  await userEvent.click(await screen.findByRole("button", { name: "I’ll go to this one: Roadmap sync" }));
  await waitFor(() => expect(screen.getByRole("heading", { name: "You go to Roadmap sync" })).toHaveFocus());
  await userEvent.click(screen.getByRole("button", { name: "Leave as it is: Budget round" }));
  await waitFor(() => expect(document.activeElement).toHaveTextContent("Not going: Budget round"));
});
