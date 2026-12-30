// What stands in "About this answer": nothing while it is closed; opened, only what hz has recorded.
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { expect, it } from "vitest";
import type { SchemaSessionMessage } from "@/api/schema";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import { AnswerFoot } from "./Foot";
import { HadWindow } from "./HadWindow";

const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const turn = `interactive-${"a".repeat(64)}`;
const answer = {
  ...{ id: "r1", seq: 4, turn_id: turn, role: "assistant", text: "Done.", at: "2026-12-28T14:03:27Z" },
  ...{ steps: 1, seconds: 72, first_word_seconds: 2.14, hz_version: "0.9.99", billing: "api", cost_usd: 0.42 },
  used: {
    ...{ requests: 2, model: "claude-sonnet-5-6-20261103" },
    ...{ input_tokens: 400, cache_read_tokens: 9_600, cache_write_tokens: 40_000, output_tokens: 1_300 },
  },
  ran_on: { model: "claude-sonnet-5-6-20261103", title: "Sonnet 5.6", effort: "high", effort_title: "High" },
} as unknown as SchemaSessionMessage;
const step = { step: 1, title: "Looked at your calendar", status: "failed" };
const change = {
  ...{
    change_id: "change-7",
    at: answer.at,
    by: "heinzel",
    why: "",
    turn_id: turn,
    kind: "made",
    title: "Bins",
    parts: [],
  },
  ...{ line: "New job: Bins", undone: false, undo: { also: [], result: [] }, no_undo: "" },
};
const card = (more: object) => ({
  ...{ id: "a1", tool: "mail_send", module: "mail", operation: "send", command: "", does: "send a mail to Anna" },
  ...{ status: "done", proposed: "2026-12-28T14:03:00Z", run: "", ...more },
});
const server = {
  "/api/heinzel/chat-turn-steps": { session_id: id, turn_id: turn, items: [step] },
  "/api/heinzel/changes": { session_id: id, changes: [change], more: false, elsewhere: [] },
  "/api/system/runner/chat/heinzel-actions": [
    {
      ...{ id: "sx-1", personal_session_id: id, context: { kind: "heinzel" } },
      actions: [
        card({}),
        card({ id: "a2", does: "too early", proposed: "2026-12-28T13:00:00Z" }),
        card({ id: "a3", does: "of a job", run: "job/run" }),
      ],
    },
  ],
  "/api/heinzel/artifacts": { artifacts: [] },
  "/api/heinzel/answer-done": {
    ...{ session_id: id, turn_id: turn, did: ["Wrote a note"] },
    notes: [
      { note: "n-1", title: "Washing", did: "new" },
      { note: "n-2", title: "", did: "deleted" },
    ],
  },
  "/api/heinzel/answer-context": {
    ...{ session_id: id, turn_id: turn, recorded: true, at: answer.at, model: "claude-sonnet-5-6-20261103" },
    tokens: 50_000,
    parts: [
      {
        ...{ kind: "rules", tokens: 7000, more: 0 },
        items: [{ what: "rules", id: null, name: null, tokens: 7000, on_demand: false, can: null, ref: "rules" }],
      },
    ],
    waiting: [{ what: "mcp-server", name: "maps", tokens: 0, tools: 0, on_demand: true, ref: "place:maps" }],
  },
  "/api/heinzel/context-text": {
    ...{ ref: "rules", what: "rules", text: "Be brief.", form: "markdown", raw: "", fields: [], entries: [] },
    ...{ kept: "exact", letters: 9, tokens: 3, on_demand: false, hidden: false, whole: true },
  },
};

const Where = () => <output hidden>{useLocation().pathname}</output>;
const show = (message: object = answer, more: Record<string, unknown> = {}) => {
  const api = mockApi({ ...server, ...more });
  const { container } = render(
    <Providers client={queryClient()}>
      <MemoryRouter>
        <AnswerFoot sessionId={id} message={message as SchemaSessionMessage} />
        <Where />
        <HadWindow sessionId={id} name="Helmi" messages={[]} />
      </MemoryRouter>
    </Providers>,
  );
  return { ...api, container, user: userEvent.setup() };
};
const row = (title: string) => screen.getByText(title, { selector: "dt" }).parentElement as HTMLElement;

it("reads nothing and speaks of no money while it is closed", () => {
  const { calls, container } = show();
  expect(container).toHaveTextContent(/^About this answer\/$/);
  expect(calls).toHaveLength(0);
});

it("says when, how long, by whom, what it did, changed and used, in that order", async () => {
  const { user, container } = show();
  await user.click(screen.getByText("About this answer"));
  expect([...container.querySelectorAll("dl > div > dt")].map((one) => one.textContent)).toEqual([
    "When",
    "How long",
    "Answered by",
    "What it did",
    "What it changed",
    "What it used",
    "Token cache",
    "Version of hz",
    "What it had in mind",
  ]);
  const when = within(row("When")).getByText(/28 December 2026/);
  expect(when).toHaveAttribute("title", expect.stringMatching(/^\d\d:03:27$/));
  expect(row("How long")).toHaveTextContent("1:12, first word after 2.1 s");
  expect(row("Answered by")).toHaveTextContent("Sonnet 5.6 claude-sonnet-5-6-20261103");
  expect(row("Answered by")).toHaveTextContent("Thinks: High · Paid by use");
  expect(await within(row("What it did")).findByText("Looked at your calendar")).toBeInTheDocument();
  expect(within(row("What it did")).getByText("did not work")).toBeInTheDocument();
  expect(await within(row("What it changed")).findByText("New job: Bins")).toBeInTheDocument();
  expect(within(row("What it changed")).getByRole("button", { name: /Undo/ })).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Washing" })).toBeInTheDocument();
  expect(screen.getByText("A note")).toHaveTextContent("A note · in the trash");
  expect(row("What it changed")).toHaveTextContent("Wrote a note.");
  expect(row("What it used")).toHaveTextContent(/50K tokens read, 1.3K written(?!.*memory)/);
  expect(row("Token cache")).toHaveTextContent(
    "19% from the cache9.6K from the cache · 40.4K new40K stored for next time",
  );
  expect(row("Token cache").querySelector("[data-cache-bar]")).toHaveAttribute("aria-hidden", "true");
  expect(row("What it used")).toHaveTextContent("Cost about 42 cents");
  expect(row("What it used")).toHaveTextContent("its AI had to read 40K tokens anew");
  expect(row("Version of hz")).toHaveTextContent("0.9.99");
  await expectAccessible(container);
});

it("tells what came from the token cache, and nothing where its AI does not say", async () => {
  const read = (input_tokens: number, cache_read_tokens?: number, cache_write_tokens?: number) => ({
    ...answer,
    used: {
      requests: 1,
      model: "claude-sonnet-5-6",
      output_tokens: 123,
      input_tokens,
      cache_read_tokens,
      cache_write_tokens,
    },
  });
  const opened = async (message: object) => {
    const { user, container } = show(message);
    await user.click(screen.getByText("About this answer"));
    const cache = screen.queryByText("Token cache", { selector: "dt" })?.parentElement ?? null;
    const said = [
      cache?.querySelector("dd")?.textContent ?? null,
      container.querySelector("[data-cache-bar]") !== null,
    ];
    expect(row("What it used")).toHaveTextContent("tokens read, 123 written");
    cleanup();
    return said;
  };
  expect(await opened(read(480, 63_620, 0))).toEqual(["99% from the cache63.6K from the cache · 0.5K\u00a0new", true]);
  expect(await opened(read(100, 0, 12_000))).toEqual([
    "Not used: everything was read anew.12K stored for next time",
    false,
  ]);
  expect(await opened(read(900, 0, 0))).toEqual([null, false]);
  // Stopped before its AI said a word: hz took the most it can have been, and that is no figure of a cache.
  const stopped = read(0, 0, 12_000);
  expect(await opened({ ...stopped, used: { ...stopped.used, model: null } })).toEqual([null, false]);
  expect(await opened(read(900))).toEqual([null, false]);
});

it("names the cards left in its time with what became of them, and no others", async () => {
  const { user } = show();
  await user.click(screen.getByText("About this answer"));
  expect(await screen.findByText("send a mail to Anna")).toHaveTextContent("done after your yes");
  expect(screen.queryByText(/too early|of a job/)).not.toBeInTheDocument();
});

it("says so when a part of what it changed can't be read, and shows the rest", async () => {
  const { user } = show(answer, { "/api/heinzel/changes": () => Response.json({ error: "no" }, { status: 500 }) });
  await user.click(screen.getByText("About this answer"));
  expect(await screen.findByRole("button", { name: "Washing" })).toBeInTheDocument();
  await waitFor(() => expect(row("What it changed")).toHaveTextContent("Some of what it changed can’t be read now."));
});

it("says so when hz had to leave a file of cards out, and never calls that nothing", async () => {
  const done = { session_id: id, turn_id: turn, did: [], notes: [], cards_left_out: true };
  const { user } = show(answer, { "/api/heinzel/answer-done": done });
  await user.click(screen.getByText("About this answer"));
  expect(await screen.findByText("send a mail to Anna")).toBeInTheDocument();
  await waitFor(() => expect(row("What it changed")).toHaveTextContent("Some of what it changed can’t be read now."));
});

it("does not say Nothing when only a file of cards can't be read", async () => {
  const { user } = show(answer, {
    "/api/heinzel/changes": { session_id: id, changes: [], more: false, elsewhere: [] },
    "/api/system/runner/chat/heinzel-actions": [],
    "/api/heinzel/answer-done": { session_id: id, turn_id: turn, did: [], notes: [], cards_left_out: true },
  });
  await user.click(screen.getByText("About this answer"));
  await waitFor(() => expect(row("What it changed")).toHaveTextContent("This can’t be read now."));
  expect(row("What it changed")).not.toHaveTextContent("Nothing");
});

it("leads to a note it wrote", async () => {
  const { user, container } = show();
  await user.click(screen.getByText("About this answer"));
  await user.click(await screen.findByRole("button", { name: "Washing" }));
  expect(container.querySelector("output")).toHaveTextContent("/heinzel/note/n-1");
});

it("says that nothing was changed, and guesses nothing that was not recorded", async () => {
  const bare = {
    ...{ id: "r0", seq: 2, role: "assistant", text: "Hi.", at: answer.at },
    turn_id: turn,
    billing: "plan",
  };
  const none = {
    "/api/heinzel/changes": { session_id: id, changes: [], more: false, elsewhere: [] },
    "/api/system/runner/chat/heinzel-actions": [],
    "/api/heinzel/answer-context": { session_id: id, turn_id: turn, recorded: false },
    "/api/heinzel/answer-done": { session_id: id, turn_id: turn, did: [], notes: [] },
  };
  const { user, container } = show(bare, none);
  await user.click(screen.getByText("About this answer"));
  await waitFor(() => expect(row("What it changed")).toHaveTextContent("Nothing"));
  expect(screen.queryByText("Token cache")).not.toBeInTheDocument();
  for (const title of ["How long", "Answered by", "What it did", "What it used"])
    expect(row(title)).toHaveTextContent("Not recorded");
  expect(screen.queryByText("Version of hz")).not.toBeInTheDocument();
  expect(container.querySelector("[data-cost]")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Look at it" }));
  expect(within(await screen.findByRole("complementary")).getByText("Not recorded")).toBeInTheDocument();
});

it("says no amount of money while a subscription pays", async () => {
  const { user, container } = show({ ...answer, billing: "plan" });
  await user.click(screen.getByText("About this answer"));
  expect(row("Answered by")).toHaveTextContent("Your subscription pays");
  expect(container).not.toHaveTextContent("$");
});

it("says that a cost is not known, where a key pays and hz knows no price", async () => {
  const { user } = show({ ...answer, cost_usd: null });
  await user.click(screen.getByText("About this answer"));
  expect(row("What it used")).toHaveTextContent("What it cost is not known.");
});

it("opens what it had in mind for this very answer, each part word for word", async () => {
  const { user, calls } = show();
  await user.click(screen.getByText("About this answer"));
  expect(calls.some(({ url }) => url.includes("answer-context"))).toBe(false);
  const open = screen.getByRole("button", { name: "Look at it" });
  await user.click(open);
  const window = await screen.findByRole("complementary", { name: "What Helmi had in mind" });
  await user.click(await within(window).findByRole("button", { name: /^Its instructions/ }));
  await user.click(within(window).getByRole("button", { name: /^Its rules and its manners/ }));
  expect(await within(window).findByText("Be brief.")).toBeInTheDocument();
  const read = calls.find(({ url }) => url.includes("context-text"));
  expect(new URL(read?.url ?? "").searchParams.get("turn_id")).toBe(turn);
  await expectAccessible(window);
  await user.keyboard("{Escape}{Escape}");
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  expect(open).toHaveFocus();
});
