// "Inside NAME" small at the right of its chat: closed it isn't there and reads nothing; open, each block answers its
// question, also with nothing in it and with a request that fails. The picture and the gauge lead to their part of it.

import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, it, vi } from "vitest";
import type { SchemaSessionMessage } from "@/api/schema";
import { Providers, queryClient } from "@/app/providers";
import { snapshot } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";
import { FacePress } from "./FacePress";
import { InsideHost } from "./InsideHost";
import { useSayKnown } from "./known";
import { openBeside } from "./parts";
import { type ChatPlace, ChatPlaceContext, setInside, useInside } from "./place";
import { RoomSign } from "./RoomSign";
import { SmallInside } from "./SmallInside";
import { useRoom } from "./useRoom";

const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const messages = [
  { id: "m1", seq: 1, role: "user", text: "What do I need for the cake?" },
  { id: "m2", seq: 2, role: "assistant", text: "Plums and yeast.", billing: "api" },
] as unknown as SchemaSessionMessage[];
const thing = (what: string, tokens: number, more: object = {}) => ({
  ...{ what, id: null, name: null, tokens, tools: null, on_demand: false, can: null },
  ...more,
});
const room = {
  ...{ session_id: id, model: "claude-sonnet-5-6", limit: 200_000, used: 30_000, measured: true, answering: false },
  parts: [
    { kind: "tools", tokens: 6000, more: 0, items: [thing("hz-tools", 6000, { tools: 21, ref: "place:hz" })] },
    {
      kind: "talk",
      tokens: 20_000,
      more: 3,
      items: [thing("its", 9000, { id: "m2", ref: "message:2" }), thing("yours", 90, { id: "m0", ref: "message:0" })],
    },
    {
      kind: "files",
      tokens: 1500,
      more: 0,
      items: [thing("file", 1500, { id: "up-1", name: "Offer.pdf", can: "remove" })],
    },
    { kind: "work", tokens: 1300, more: 0, items: [] },
    { kind: "itself", tokens: 1200, more: 0, items: [thing("role", 120, { can: "change-role" })] },
    { kind: "reserve", tokens: 16_000, more: 0, items: [] },
    { kind: "free", tokens: 154_000, more: 0, items: [] },
  ],
  ...{
    talk: 2055,
    talk_room: 13_700,
    on_demand: 41,
    questions_left: 26,
    next_billing: "api",
    next_usd: 0.02,
    next_usd_cold: 0.3,
    cached_until: null,
  },
  ...{ summed_up_at: "2026-12-26T09:12:00Z", summed_up: 12, can_sum_up: true },
  ...{ counted: 29_412, counted_at: "2026-12-26T09:15:00Z", sums_up_at: null },
  lengths: [
    { kb: 24, tokens: 6900 },
    { kb: 48, tokens: 13_700 },
  ],
  waiting: [
    thing("mcp-server", 0, { id: "films", name: "Films", tools: 31, on_demand: true, waits: 13_000 }),
    thing("mcp-server", 0, { id: "maps", name: "Maps", tools: 10, on_demand: true, waits: null }),
    thing("mcp-server", 0, { id: "plants", name: "Plants", tools: 0, on_demand: true, waits: null }),
  ],
  waiting_more: 0,
};
const facts = {
  session_id: id,
  so_far: { messages: 2, answers: 1, since: null, seconds: 12, cost_usd: 0.01, covered_usd: 0, unpriced: 0 },
  levels: [
    { level: "low", model: "claude-sonnet-5-6", title: "Claude Sonnet 5.6", named: true, about_usd: 0.0067 },
    { level: "auto", model: "claude-sonnet-5-6", title: "Claude Sonnet 5.6", named: false, about_usd: 0.0069 },
  ],
};
const summary = {
  ...{ session_id: id, text: "- You buy plums at the market.\n- The bus leaves at 8:15.", messages: 12 },
  ...{ at: "2026-12-26T09:12:00Z", incomplete: false, added: [] as object[] },
};
const answers = (said = messages) => ({
  "/api/heinzel/session": { ...snapshot, schedule: null, messages: said },
  "/api/heinzel/sessions": { sessions: [] },
  "/api/heinzel/chat-context": { ...room },
  "/api/heinzel/chat-inside": facts,
  "/api/heinzel/chat-tools": { session_id: id, places: [] },
  "/api/heinzel/files": { files: [] },
  "/api/heinzel/sum-up": room,
  "/api/heinzel/sum-up-at": { ...room, sums_up_at: 24 },
  "/api/heinzel/commands": { able: true, why: "", running: [], ended: [] },
  "/api/heinzel/heard": { heard: [], now: {}, as_of: null },
  "/api/heinzel/chat-summary": summary,
  "/api/heinzel/add-to-summary": { ...summary, added: [{ id: "l1", text: "Anna eats no nuts." }] },
  "/api/heinzel/take-out-of-summary": summary,
  "/api/heinzel/file-drop": { files: [] },
});

function Chat({ messages }: { messages: SchemaSessionMessage[] }) {
  const inside = useInside(id);
  const room = useRoom(id, messages, inside.open);
  useSayKnown({ sessionId: id, room, work: null, stopping: false, turns: [], onCheckIn: undefined });
  return (
    <div>
      <button ref={inside.button} type="button" aria-expanded={inside.open} onClick={inside.toggle}>
        Look inside
      </button>
      <FacePress name="Helmi" button={inside.picture} onPress={() => inside.go("customize", "who")}>
        <span />
      </FacePress>
      {room.room && room.shown && (
        <RoomSign name="Helmi" room={room.room} onPress={(button) => inside.go("now", "mind", button)} />
      )}
      <SmallInside of={inside} sessionId={id} name="Helmi" />
      <p id="message-2">Here</p>
    </div>
  );
}
const show = (
  open: boolean,
  more: Record<string, unknown> = {},
  said = messages,
  panel: ChatPlace["panel"] = "right",
) => {
  const api = mockApi({ ...answers(said), ...more });
  setInside(open);
  render(
    <Providers client={queryClient()}>
      <MemoryRouter initialEntries={["/doctor"]}>
        <ChatPlaceContext value={{ panel, width: 360, large: null }}>
          <Chat messages={said} />
          <InsideHost beside pageSeen chatSeen sheet={panel === "sheet"} />
        </ChatPlaceContext>
      </MemoryRouter>
    </Providers>,
  );
  const asked = () => api.calls.map(({ url }) => new URL(url).pathname.split("/").at(-1));
  return { ...api, asked, user: userEvent.setup() };
};
const GAUGE = "Room for about 26 more questions. See what Helmi has in mind";

beforeEach(() => {
  openBeside("now");
  setInside(false);
});

it("reads only what the message field shows while it is closed", async () => {
  const { asked } = show(false);
  await screen.findByRole("button", { name: GAUGE });
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  expect(asked()).toEqual(["chat-context"]);
});

it("leads from the gauge to how full it is and with what, the largest first, and Escape leads back", async () => {
  const { user } = show(false, {}, messages, "sheet");
  const sign = await screen.findByRole("button", { name: GAUGE });
  await user.click(sign);
  const window = within(await screen.findByRole("region", { name: "What Helmi has in mind" }));
  await waitFor(() => expect(window.getByRole("heading", { name: "What Helmi has in mind" })).toHaveFocus());
  expect(screen.getAllByRole("complementary"), "one view, and no second one for the gauge").toHaveLength(1);
  expect(window.getByText("15 % used")).toBeInTheDocument();
  expect(window.getByText("29.4K / 200K")).toBeInTheDocument();
  expect(window.getByText(/^Counted by its AI at/)).toBeInTheDocument();
  expect(window.getAllByRole("listitem").map(({ textContent }) => textContent)).toEqual([
    "Your talk19.6K10 %",
    "Tools (21)5.9K3 %",
    "Files and pictures (1)1.5K<1 %",
    "What it looks at now1.3K<1 %",
    "Its task and jobs1.2K<1 %",
    "Kept free for the answer16K8 %",
    "Free154.6K77 %",
    "41 tools, fetched when needed13K+–",
  ]);
  expect(window.getByText("Room for about 26 more questions.")).toBeInTheDocument();
  expect(window.getByText("The next question costs about 30 cents.")).toBeInTheDocument();
  expect(window.getByText("About 11.6K until it sums up")).toBeInTheDocument();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  expect(sign).toHaveFocus();
});

it("opens Customize from the picture, and closes with a second press on it", async () => {
  const { user } = show(false);
  const picture = await screen.findByRole("button", { name: "Customize Helmi" });
  await user.click(picture);
  const view = within(await screen.findByRole("complementary", { name: "Inside Helmi" }));
  expect(view.getByRole("tab", { name: "Customize" })).toHaveAttribute("aria-selected", "true");
  await waitFor(() => expect(view.getByRole("heading", { name: "Helmi" })).toHaveFocus());
  await user.click(await screen.findByRole("button", { name: GAUGE }));
  expect(view.getByRole("tab", { name: "Now" })).toHaveAttribute("aria-selected", "true");
  await user.click(picture);
  expect(view.getByRole("tab", { name: "Customize" })).toHaveAttribute("aria-selected", "true");
  await user.click(picture);
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  expect(picture).toHaveFocus();
});

it("changes the price at the moment its AI forgets the talk, and says why it is more", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date("2026-12-28T09:00:00Z") });
  try {
    const until = { cached_until: "2026-12-28T09:05:00Z", next_usd: 0.004, next_usd_cold: 0.09 };
    show(true, { "/api/heinzel/chat-context": { ...room, ...until } });
    expect(await screen.findByText("The next question costs less than 1 cent.")).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(5 * 60_000 + 1000));
    expect(
      screen.getByText(
        "The next question costs about 9 cents: Helmi’s AI has to read everything first, as at the start and after a break. The ones right after it cost less.",
      ),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/The next question costs/)).toHaveLength(1);
  } finally {
    vi.useRealTimers();
  }
});

const cache = { answers: 44, used: 41, cached_tokens: 1_160_000, new_tokens: 40_000, stored_tokens: 38_000 };
const cost = async (user: ReturnType<typeof userEvent.setup>) => {
  await user.click(await screen.findByRole("tab", { name: "Customize" }));
  await user.click(await screen.findByRole("button", { name: /cost/ }));
  return within(await screen.findByRole("region", { name: "This chat so far" }));
};
const total = { since: "2026-12-01T00:00:00Z", runs: 9, tokens: 100, cost_usd: 3.4, covered_usd: 0, unpriced: 0 };
const usage = (month: object) => ({
  ...{ period: "month", by: "heinzel", budget_usd: 5, level: 0, tone: "ok", label: "", breakdowns: {} },
  ...{ today: total, week: total, month: { ...total, ...month } },
});

it("tells what the token cache gave this chat, and says by itself when it has run out", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date("2026-12-28T09:00:00Z") });
  try {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    show(true, {
      "/api/heinzel/chat-inside": { ...facts, so_far: { ...facts.so_far, answers: 46, cache } },
      "/api/heinzel/chat-context": { ...room, cached_until: "2026-12-28T09:05:00Z" },
      "/api/ai/usage": usage({ cached_tokens: 940, new_tokens: 60 }),
    });
    await cost(user);
    const block = within(await screen.findByRole("region", { name: "Token cache" }));
    expect(block.getByText("97% from the cache")).toBeInTheDocument();
    expect(block.getByText("1.2M from the cache · 40K new")).toBeInTheDocument();
    expect(block.getByText("Stored for next time").nextSibling).toHaveTextContent("38K");
    expect(block.getByText("Used by").nextSibling).toHaveTextContent("41 of 44 answers");
    expect(block.getByText("All Heinzels this month").nextSibling).toHaveTextContent("94%");
    expect(block.getByText("No cache figures for 2 more answers.")).toBeInTheDocument();
    expect(block.getByText(/^Holds until about \d\d:05$/)).toBeInTheDocument();
    await expectAccessible(screen.getByRole("region", { name: "Token cache" }));
    await act(() => vi.advanceTimersByTimeAsync(5 * 60_000 + 1000));
    expect(block.getByText("Run out: the next question reads everything anew.")).toBeInTheDocument();
    expect(block.queryByText(/^Holds until/)).not.toBeInTheDocument();
  } finally {
    vi.useRealTimers();
  }
});

it("says that the token cache was not used, and nothing at all where hz has no figures of it", async () => {
  const none = { answers: 1, used: 0, cached_tokens: 0, new_tokens: 9000, stored_tokens: 9000 };
  const { user } = show(true, {
    "/api/heinzel/chat-inside": { ...facts, so_far: { ...facts.so_far, cache: none } },
    "/api/ai/usage": usage({}), // of an hz before this one
  });
  await cost(user);
  const block = within(await screen.findByRole("region", { name: "Token cache" }));
  expect(block.getByText("Not used: everything was read anew.")).toBeInTheDocument();
  expect(block.getByText("0 of 1 answer")).toBeInTheDocument();
  expect(block.queryByText(/%|Holds|Run out|this month|No cache figures/)).not.toBeInTheDocument();
  cleanup();
  const { user: other } = show(true, { "/api/ai/usage": usage({ cached_tokens: 940, new_tokens: 60 }) });
  expect((await cost(other)).getByText("Worked")).toBeInTheDocument();
  expect(screen.queryByText("Token cache")).not.toBeInTheDocument();
});

it("says only that there are no figures of older answers, and tells each amount as it is", async () => {
  const some = { answers: 4, used: 4, cached_tokens: 7_940_000, new_tokens: 312_000, stored_tokens: 0 };
  const { user } = show(true, {
    "/api/heinzel/chat-inside": { ...facts, so_far: { ...facts.so_far, answers: 5, cache: some } },
  });
  await cost(user);
  const block = within(await screen.findByRole("region", { name: "Token cache" }));
  expect(block.getByText("No cache figures for 1 more answer.")).toBeInTheDocument();
  expect(block.getByText("7.9M from the cache · 312K new")).toBeInTheDocument();
});

it("says what each line is once it is open, and guesses no size", async () => {
  const { user } = show(true);
  await user.click(await screen.findByRole("button", { name: /^Tools/ }));
  expect(screen.getByText("What it can do in this app. Always there.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /^41 tools, fetched when needed/ }));
  expect(screen.getByText("31 tools · about 13K once fetched")).toBeInTheDocument();
  expect(screen.getByText("10 tools")).toBeInTheDocument();
  // Nothing says "0 tools", or that something isn't known.
  expect(screen.queryByText(/\b0 tools|not known|\?/)).not.toBeInTheDocument();
});

it("says that all is a guess before its AI has counted", async () => {
  show(true, { "/api/heinzel/chat-context": { ...room, measured: false, counted: null, counted_at: null } });
  expect(await screen.findByText("about 15 % used")).toBeInTheDocument();
  expect(screen.getByText(/^All of it is a guess/)).toBeInTheDocument();
});

it("lets a person choose when it sums up", async () => {
  const { user, calls } = show(true);
  const choice = await screen.findByRole("combobox", { name: "Sum up at" });
  expect(choice).toHaveDisplayValue("By itself");
  await user.selectOptions(choice, "about 6.9K of talk");
  const told = calls.find(({ url }) => url.endsWith("/sum-up-at"));
  expect(await told?.clone().json()).toEqual({ session_id: id, kb: 24 });
});

it("does the one thing that fits each part, and shows what it kept", async () => {
  const { user, calls } = show(false);
  await user.click(await screen.findByRole("button", { name: /^Room for about/ }));
  await user.click(screen.getByRole("button", { name: /^Files and pictures/ }));
  await user.click(screen.getByRole("button", { name: "Take out: Offer.pdf" }));
  const dropped = calls.find(({ url }) => url.endsWith("/file-drop"));
  expect(await dropped?.clone().json()).toEqual({ session_id: id, file: "up-1" });
  await user.click(await screen.findByRole("button", { name: "Sum up now" }));
  expect(calls.some(({ url }) => url.endsWith("/sum-up"))).toBe(true);
  await user.click(await screen.findByRole("button", { name: "Read its summary" }));
  expect(await screen.findByText("You buy plums at the market.")).toBeInTheDocument();
  await user.type(screen.getByLabelText(/^Is something missing/), "Anna eats no nuts.");
  await user.click(screen.getByRole("button", { name: "Add" }));
  await user.click(await screen.findByRole("button", { name: "Take out: Anna eats no nuts." }));
  await waitFor(() => expect(screen.queryByText("Added by you")).not.toBeInTheDocument());
  const taken = calls.find(({ url }) => url.endsWith("/take-out-of-summary"));
  expect(await taken?.clone().json()).toEqual({ session_id: id, line_id: "l1" });
});

const text = (ref: string, more: object = {}) => ({
  ...{ ref, what: "its", name: null, place: null, text: "Plums and yeast.", form: "markdown", raw: "" },
  ...{ fields: [], entries: [], kept: "exact", letters: 40, tokens: 12, at: null, on_demand: false },
  ...{ hidden: false, whole: true, id: null, seq: null, can: null },
  ...more,
});
const LONG = `Rule one: **be brief**. ${"Say it plainly. ".repeat(60)}Rule one ends.`;
const FIELDS = [{ name: "day", kind: "string", needed: true, text: "Which day." }];
const TEXTS: Record<string, object> = {
  "message:2": text("message:2", { id: "m2", raw: '{"role": "assistant", "text": "Plums and yeast."}' }),
  "message:0": text("message:0", { what: "yours", id: "m0", text: "", kept: "expired" }),
  "place:hz": text("place:hz", {
    ...{ what: "hz-tools", text: "" },
    entries: [
      { ref: "tool:hz:clock", name: "clock", text: "Says the time." },
      { ref: "tool:hz:bell", name: "bell", text: "Rings." },
    ],
  }),
  "tool:hz:clock": text("tool:hz:clock", { what: "tool", name: "clock", place: "hz", text: "Says.", fields: FIELDS }),
  "tool:hz:bell": text("tool:hz:bell", { what: "tool", name: "bell", place: "hz", text: "Rings loudly." }),
  rules: text("rules", { what: "rules", text: LONG }),
};
const reads = {
  "/api/heinzel/context-text": (request: Request) => TEXTS[new URL(request.url).searchParams.get("ref") ?? ""],
};

it("reads every thing word for word only once it is pressed, and leads back to the very line", async () => {
  const { user, asked } = show(false, reads);
  await user.click(await screen.findByRole("button", { name: /^Room for about/ }));
  const window = await screen.findByRole("complementary", { name: "Inside Helmi" });
  await user.click(screen.getByRole("button", { name: /^Your talk/ }));
  const row = screen.getByRole("button", { name: /^Helmi: “Plums and yeast.”/ });
  expect(asked()).not.toContain("context-text");
  await user.click(row);
  const view = await within(window).findByRole("region", { name: "An answer" });
  expect(view).toHaveFocus();
  expect(within(view).getByText("Plums and yeast.")).toBeInTheDocument();
  expect(within(view).getByText("Helmi wrote it.")).toBeInTheDocument();
  // As its AI gets it is one press away, and Copy takes what stands on the screen.
  await user.click(within(view).getByRole("button", { name: "Copy the text" }));
  await waitFor(async () => expect(await navigator.clipboard.readText()).toBe("Plums and yeast."));
  await user.click(within(view).getByRole("button", { name: "As its AI gets it" }));
  expect(within(view).getByText(/"role": "assistant"/)).toBeInTheDocument();
  await user.click(within(view).getByRole("button", { name: /^Cop/ }));
  await waitFor(async () => expect(await navigator.clipboard.readText()).toMatch(/^\{"role": "assistant"/));
  await expectAccessible(window);
  await user.click(within(view).getByRole("button", { name: "Next" }));
  expect(await within(window).findByRole("region", { name: "A message of yours" })).toBeInTheDocument();
  expect(screen.getByText("It is gone by now.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Next" })).toHaveAttribute("aria-disabled", "true");
  await user.click(screen.getByRole("button", { name: "Previous" }));
  await screen.findByRole("region", { name: "An answer" });
  // Escape leads back to the list, and only the next one closes the window.
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("region", { name: "An answer" })).not.toBeInTheDocument();
  expect(row).toHaveFocus();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
});

it("goes from the tools to one tool with what it is given, and back to its line", async () => {
  const { user } = show(false, reads);
  await user.click(await screen.findByRole("button", { name: /^Room for about/ }));
  await user.click(screen.getByRole("button", { name: /^Tools/ }));
  await user.click(screen.getByRole("button", { name: /^What hz itself can do/ }));
  await user.click(await screen.findByRole("button", { name: /^clock/ }));
  const tool = await screen.findByRole("region", { name: "clock" });
  expect(within(tool).getByText("day · string · needed")).toBeInTheDocument();
  expect(within(tool).getByText("Which day.")).toBeInTheDocument();
  await user.click(within(tool).getByRole("button", { name: "Copy the text" }));
  await waitFor(async () => expect(await navigator.clipboard.readText()).toBe("Says.\nday: Which day."));
  await user.click(within(tool).getByRole("button", { name: "Next" }));
  expect(await screen.findByText("Rings loudly.")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Back" }));
  await waitFor(() => expect(screen.getByRole("button", { name: /^bell/ })).toHaveFocus());
});

it("leads from an answer that is read to its place in the chat", async () => {
  const { user } = show(false, reads);
  await user.click(await screen.findByRole("button", { name: /^Room for about/ }));
  await user.click(screen.getByRole("button", { name: /^Your talk/ }));
  await user.click(screen.getByRole("button", { name: /^Helmi: “Plums and yeast.”/ }));
  await user.click(await screen.findByRole("button", { name: "Go there" }));
  expect(screen.getByRole("complementary"), "beside the chat it covers nothing").toBeInTheDocument();
});

it("finds words in a long text, also across bold ones, and says how often", async () => {
  const rules = { kind: "rules", tokens: 900, more: 0, items: [thing("rules", 900, { ref: "rules" })] };
  const { user } = show(true, { ...reads, "/api/heinzel/chat-context": { ...room, parts: [rules] } });
  await user.click(await screen.findByRole("button", { name: /^Its instructions/ }));
  await user.click(screen.getByRole("button", { name: /^Its rules and its manners/ }));
  const field = await screen.findByRole("searchbox", { name: "Find in this text" });
  await user.type(field, "one: be brief");
  expect(await screen.findByText("1 of 1")).toBeInTheDocument();
  await user.clear(field);
  await user.type(field, "rule one{Enter}");
  expect(await screen.findByText("2 of 2")).toBeInTheDocument();
  await user.type(field, "x");
  expect(await screen.findByText("Not found")).toBeInTheDocument();
});

it("lists also the smaller ones once somebody asks for them", async () => {
  const [tools, talk, ...rest] = room.parts;
  const all = [...(talk?.items ?? []), thing("its", 5, { name: "The smallest", ref: "message:9" })];
  const { user } = show(true, {
    "/api/heinzel/chat-context": (request: Request) =>
      new URL(request.url).searchParams.get("every") === "true"
        ? { ...room, parts: [tools, { ...talk, items: all, more: 0 }, ...rest] }
        : room,
  });
  await user.click(await screen.findByRole("button", { name: /^Your talk/ }));
  await user.click(screen.getByRole("button", { name: "Show 3 smaller ones" }));
  expect(await screen.findByRole("button", { name: /^The smallest/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /smaller ones/ })).not.toBeInTheDocument();
});

it("says so where a text can't be read, and tries again", async () => {
  const { user } = show(true, { "/api/heinzel/context-text": { status: 500, body: {} } });
  await user.click(await screen.findByRole("button", { name: /^Tools/ }));
  await user.click(screen.getByRole("button", { name: /^What hz itself can do/ }));
  const view = await screen.findByRole("region", { name: "Word for word" });
  expect(await within(view).findByRole("alert")).toHaveTextContent("This can’t be read now.");
  expect(within(view).getByRole("button", { name: "Try again" })).toBeInTheDocument();
});

it("shows what it senses now, what it last heard, and the lines word for word", async () => {
  const line = (time: string, sheet: object) => `[Sat 2026-12-26 ${time}] What you sense: ${JSON.stringify(sheet)}`;
  const first = line("09:20", { day: "2026-12-26", outside: { weather: "rain", degrees: 4 }, power: "plugged in" });
  const heard = {
    heard: [{ at: "2026-12-26T08:20:00Z", lines: [first, "How you are: {}"] }],
    now: { day: "2026-12-26", outside: { weather: "snow", degrees: 1 }, power: "plugged in", moon: "full" },
    as_of: "2026-12-26T13:20:00Z",
  };
  const { user } = show(true, { "/api/heinzel/heard": heard });
  const block = within(await screen.findByRole("region", { name: "What Helmi senses" }));
  await user.click(await block.findByRole("button", { name: /^snow, 1 °C/ }));
  expect(await block.findByText("snow, 1 °C", { selector: "dd *, dd" })).toBeInTheDocument();
  expect(block.getByText("It last heard: rain, 4 °C.")).toBeInTheDocument();
  expect(block.getAllByText(/^It last heard/)).toHaveLength(1);
  expect(block.getByText("Moon")).toBeInTheDocument(); // hz tells it, so it is not hidden
  expect(block.queryByText(first)).not.toBeInTheDocument();
  await user.click(block.getByRole("button", { name: "Word for word, as its AI reads it" }));
  expect(block.getByText(/go to the company whose AI answers/)).toBeInTheDocument();
  expect(block.getByText(first)).toBeInTheDocument();
  expect(block.getByText("How you are: {}")).toBeInTheDocument();
});

it("shows what is at work, and that nothing is", async () => {
  const running = {
    ...{ kind: "helper", id: "h1", session_id: id, heinzel: "Helmi", name: "Looks for plum cakes", command: "" },
    ...{ folder: "", state: "running", background: true, network: false, started: new Date().toISOString() },
    ...{ until: "", ended: null, words: "", last: "Reads a page" },
  };
  show(true, { "/api/heinzel/commands": { able: true, why: "", running: [running], ended: [] } });
  const block = within(await screen.findByRole("region", { name: "At work" }));
  expect(await block.findByText("Looks for plum cakes")).toBeInTheDocument();
  expect(block.getByRole("button", { name: "Stop: Looks for plum cakes" })).toBeInTheDocument();
  expect(block.queryByText("Nothing is running beside the talk.")).not.toBeInTheDocument();
});

it("has its tabs, reads only the open one, and the arrow keys move between them", async () => {
  const { user } = show(true);
  const now = await screen.findByRole("tab", { name: "Now" });
  expect(now).toHaveAttribute("aria-selected", "true");
  now.focus();
  await user.keyboard("{ArrowRight}");
  expect(screen.getByRole("tab", { name: "Done" })).toHaveFocus();
  expect(screen.getByRole("tab", { name: "Done" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("region", { name: "What Helmi has in mind" })).not.toBeInTheDocument();
  await user.keyboard("{Home}");
  expect(await screen.findByRole("region", { name: "What Helmi has in mind" })).toBeInTheDocument();
});

it("switches a connector off for this chat alone, and back", async () => {
  const recipes = { place: "known:recipes", name: "Recipes", state: "ready", yes_as: "mcp:recipes", off_here: false };
  const list = (off_here: boolean) => ({ places: [{ ...recipes, off_here }], hidden: [], machine: "Mac", here: true });
  const tools = { kind: "connectors", tokens: 6000, more: 0 };
  const items = [thing("mcp-server", 640, { id: "recipes", name: "Recipes", tools: 38, can: "connection-settings" })];
  const { user, calls } = show(false, {
    "/api/heinzel/chat-context": { ...room, parts: [{ ...tools, items }] },
    "/api/heinzel/tool-places": list(false),
    "/api/heinzel/switch-place": list(true),
  });
  await user.click(await screen.findByRole("button", { name: /^Room for about/ }));
  await user.click(screen.getByRole("button", { name: /^Connectors/ }));
  await user.click(await screen.findByRole("button", { name: "Switch off for this chat: Recipes" }));
  await user.click(await screen.findByRole("button", { name: "Undo" }));
  await waitFor(() => expect(screen.queryByText(/^Recipes is off in this chat/)).not.toBeInTheDocument());
  const told = calls.filter(({ url }) => url.endsWith("/switch-place")).map((call) => call.clone().json());
  const each = { place: "known:recipes", session_id: id };
  expect(await Promise.all(told)).toEqual([
    { ...each, on: false },
    { ...each, on: true },
  ]);
});

it("says in hz's own sentence why it did not sum up", async () => {
  const no = "A message still waits for its answer.";
  const { user } = show(false, { "/api/heinzel/sum-up": { status: 400, body: { error: no } } });
  await user.click(await screen.findByRole("button", { name: /^Room for about/ }));
  await user.click(await screen.findByRole("button", { name: "Sum up now" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(no);
});

it("stays calm where a long talk fills the room, for that mends itself", async () => {
  show(true, { "/api/heinzel/chat-context": { ...room, talk: 12_100, questions_left: 3 } });
  expect(await screen.findByText("15 % used")).not.toHaveClass("text-warn");
  const panel = within(screen.getByRole("complementary"));
  expect(panel.getByText(/Room for about 3 more questions/)).toBeInTheDocument();
  expect(screen.getByText("About 1.6K until it sums up")).toBeInTheDocument();
});

it("says what the person can do where files and connectors fill it", async () => {
  show(true, { "/api/heinzel/chat-context": { ...room, used: 180_000 } });
  expect(await screen.findByText("90 % used")).toHaveClass("text-warn");
  expect(screen.getByText("Take out a file or switch off a connector below.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /^Files and pictures/ })).toBeInTheDocument();
});

it("says no amount of money anywhere while a subscription pays", async () => {
  const [asks, answer] = messages as [SchemaSessionMessage, SchemaSessionMessage];
  const covered = { ...facts, so_far: { ...facts.so_far, covered_usd: 0.01 } };
  const { user } = show(
    true,
    {
      "/api/heinzel/chat-inside": covered,
      "/api/heinzel/chat-context": { ...room, next_billing: "plan", next_usd: null, next_usd_cold: null },
    },
    [asks, { ...answer, billing: "plan" }],
  );
  expect(await screen.findByText("Your subscription pays for it.")).toBeInTheDocument();
  await user.click(screen.getByRole("tab", { name: "Customize" }));
  await user.click(await screen.findByRole("button", { name: /cost/ }));
  expect(await screen.findByText("Your subscription pays")).toBeInTheDocument();
  expect(screen.queryByText(/cent|\$/)).not.toBeInTheDocument();
});

it("names the price once a key pays for the next question, though the plan paid for the last answer", async () => {
  const [asks, answer] = messages as [SchemaSessionMessage, SchemaSessionMessage];
  show(true, {}, [asks, { ...answer, billing: "plan" }]);
  expect(await screen.findByText("The next question costs about 30 cents.")).toBeInTheDocument();
  expect(screen.queryByText("Your subscription pays for it.")).not.toBeInTheDocument();
});

it("says nothing of who pays while nobody can tell", async () => {
  const [asks, answer] = messages as [SchemaSessionMessage, SchemaSessionMessage];
  const nobody = { ...room, next_billing: null, next_usd: null, next_usd_cold: null };
  show(true, { "/api/heinzel/chat-context": nobody }, [asks, { ...answer, billing: "plan" }]);
  expect(await screen.findByText("15 % used")).toBeInTheDocument();
  expect(screen.queryByText(/subscription|next question costs/)).not.toBeInTheDocument();
});

it("answers with one sentence and a press where a read fails, and goes on beside it", async () => {
  const { user } = show(true, {
    "/api/heinzel/chat-context": { status: 500, body: { error: "It broke." } },
  });
  expect(await screen.findByText("How much it has in mind can’t be read now.")).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "At work" })).toBeInTheDocument();
  mockApi(answers());
  await user.click(screen.getAllByRole("button", { name: "Try again" })[0] as HTMLElement);
  expect(await screen.findByText("15 % used")).toBeInTheDocument();
});

it("lists what was given in this chat, and takes one away", async () => {
  const offer = { id: "up-1", kind: "pdf", name: "Offer.pdf", bytes: 812_000, pages: 18, here: true, sent: true };
  let files = [offer];
  const drop = vi.fn(() => {
    files = [];
    return { files };
  });
  const { user } = show(true, { "/api/heinzel/files": () => ({ files }), "/api/heinzel/file-drop": drop });
  const block = within(await screen.findByRole("region", { name: "In this chat" }));
  expect(block.getByRole("button", { name: /^Offer\.pdf/ })).toBeInTheDocument();
  await user.click(block.getByRole("button", { name: "Take Offer.pdf away" }));
  await expect.poll(() => screen.queryByRole("region", { name: "In this chat" })).toBeNull();
  expect(drop).toHaveBeenCalledOnce();
});
