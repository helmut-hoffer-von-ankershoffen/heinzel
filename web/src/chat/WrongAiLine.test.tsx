import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";
import { DRAFT_PREFIX } from "@/lib/keptDrafts";
import { renderPage } from "@/test/heinzelPage";
import { pip } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { DurableSession } from "./DurableSession";
import { queueDurableSend } from "./durableDraft";

const runs_as = { provider: null, model: "a", effort: null, level: null };
const LOGIN = "claude auth login";
const option = (name: string, title: string, heinzels = true, status = "signed in") => ({
  name,
  title,
  heinzels,
  status,
  models: [],
});

/** Pip's chat with the AI this hz uses, and the one set on Pip itself. */
function chat({
  selected,
  provider = null,
  problem = null,
  limit = null,
  ready = true,
}: {
  selected: string | null;
  provider?: string | null;
  problem?: string | null;
  limit?: string | null;
  /** Whether another AI is signed in that Heinzels can work through. */
  ready?: boolean;
}) {
  const api = mockApi({
    "/api/heinzel/session": {
      session_id: pip,
      name: "Pip",
      state: "awake",
      messages: [],
      proposals: [],
      has_more: false,
    },
    "/api/heinzel/level": {
      session_id: pip,
      level: "auto",
      provider,
      model: null,
      profile_revision: 1,
      runs_as: problem ? null : runs_as,
      problem,
      limit,
    },
    "/api/ai/access/list": {
      selected,
      options: [
        { ...option("claude-code", "Claude Code", true, ready ? "signed in" : "not signed in"), fix: LOGIN },
        option("codex", "Codex", false),
        option("acme", "Acme", true, ready ? "signed in" : "not signed in"),
        option("keyed", "Keyed", true, "not signed in"),
        { ...option("paid", "Paid by use"), key: "set" },
      ],
      uses: [],
    },
    "/api/ai/access/use": { selected: "claude-code" },
    "/api/heinzel/set-level": { session_id: pip, level: "auto", provider: "acme", profile_revision: 2 },
    "/api/heinzel/chat": { session_id: pip, request_id: "r", disposition: "queued", inbox_position: 1 },
  });
  renderPage(<DurableSession sessionId={pip} onClose={() => {}} />);
  return api;
}

const settings = `/heinzel/${pip}?settings=ai`;
const codex = "Heinzels can't work through Codex yet. Choose another AI in Settings, AI.";
const own = "Heinzels can't work through Codex yet. Choose another AI inside this Heinzel, under Customize.";
const none = "No AI is chosen yet. Choose one in Settings, AI.";
const spent = "This Heinzel has reached your limit of $10.00 a month. It goes on next month, or when you raise it.";
const month = "heinzel.session_max_usd";
const keyless = "Keyed has no key yet. Add one in Settings, AI.";

const cannot = "Pip can’t answer through Codex.";
const waits = "Pip can’t answer yet: Keyed needs you to sign in.";

it.each([
  [{ selected: "codex", problem: codex }, cannot, "Open Settings, AI", settings],
  [{ selected: null, problem: none }, "Pip has no AI to answer with yet.", "Open Settings, AI", settings],
  [
    { selected: "claude-code", provider: "codex", problem: own },
    cannot,
    "Choose another AI",
    `/heinzel/${pip}?open=ai`,
  ],
  [{ selected: "keyed", problem: keyless }, waits, "Sign in", settings],
  [{ selected: "acme", provider: "keyed", problem: keyless }, waits, "Sign in", settings], // signed in to there
  [{ selected: "gone", problem: codex }, "Pip has no AI to answer with yet.", "Open Settings, AI", settings], // removed
])("says before anybody types that no message can be answered: %j", async (given, says, press, where) => {
  // The one that is paid by use is ready, too, and never offered: it would cost money nobody spoke of.
  chat({ ...given, ready: false });
  expect(await screen.findByText(says)).toBeVisible();
  expect(screen.getByRole("link", { name: press })).toHaveAttribute("href", where);
  expect(screen.queryByRole("button", { name: /^Use another/ })).toBeNull();
  expect(screen.getByRole("textbox", { name: "Message Pip" })).toBeEnabled();
});

it("names the command that signs in, where the AI has one", async () => {
  chat({ selected: "claude-code", problem: "Claude Code is not signed in.", ready: false });
  expect(await screen.findByText("Pip can’t answer yet: Claude Code needs you to sign in.")).toBeVisible();
  expect(screen.getByText(LOGIN)).toBeVisible();
  expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", settings);
});

it("says that a limit is reached in hz's own sentence, with the way to that limit", async () => {
  chat({ selected: "acme", problem: spent, limit: month });
  expect(await screen.findByText(spent)).toBeVisible();
  const change = screen.getByRole("link", { name: "Change the limit" });
  expect(change).toHaveAttribute("href", `/heinzel/${pip}?settings=&q=${month}`);
  expect(screen.queryByRole("button", { name: /^Use another/ })).toBeNull();
});

it("offers another AI that is ready, and changes nothing before the press", async () => {
  const { calls } = chat({ selected: "codex", problem: codex });
  const use = await screen.findByRole("button", { name: "Use another AI: Claude Code" });
  const changed = () => calls.filter(({ url }) => url.includes("/ai/access/use"));
  expect(changed()).toEqual([]);
  fireEvent.click(use);
  await waitFor(() => expect(changed()).toHaveLength(1));
});

it("puts what the sentence asks for first and another AI second, for this Heinzel where it has its own", async () => {
  const { calls } = chat({ selected: "acme", provider: "keyed", problem: keyless });
  const use = await screen.findByRole("button", { name: /^Use another AI: / });
  const signIn = screen.getByRole("link", { name: "Sign in" });
  expect(signIn.compareDocumentPosition(use) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  fireEvent.click(use);
  // Pip has an AI of its own, so changing the one for all would not help it.
  await waitFor(() =>
    expect(calls.some(({ url, method }) => method === "POST" && url.includes("/set-level"))).toBe(true),
  );
  expect(calls.filter(({ url }) => url.includes("/ai/access/use"))).toEqual([]);
});

it("keeps the words in the field and sends nothing that could only fail", async () => {
  const { calls } = chat({ selected: "codex", problem: codex });
  await screen.findByText(cannot);
  const field = screen.getByRole("textbox", { name: "Message Pip" });
  fireEvent.change(field, { target: { value: "What is on today?" } });
  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  fireEvent.keyDown(field, { key: "Enter" });
  await new Promise((done) => setTimeout(done, 50));
  expect(field).toHaveValue("What is on today?");
  expect(calls.filter(({ url, method }) => method === "POST" && url.includes("/heinzel/chat"))).toEqual([]);
  expect(screen.queryByRole("list", { name: "Three things to try" })).toBeNull();
  expect(screen.queryByText("What can I do for you?")).toBeNull(); // it can do nothing yet
});

it.each([
  { selected: "claude-code" },
  { selected: "acme" },
  { selected: "claude-code", problem: "It can't be held to this exact model" }, // changed on its own page, said there
  { selected: "acme", problem: "The model is gone" },
])("says nothing of it where that is not the reason: %j", async (given) => {
  const { calls } = chat(given);
  await screen.findByRole("textbox", { name: "Message Pip" });
  await waitFor(() => expect(calls.some(({ url }) => url.includes("/ai/access/list"))).toBe(true));
  expect(screen.queryByRole("link", { name: /Open Settings, AI|Choose another AI|Sign in/ })).toBeNull();
  expect(screen.queryByText(/can’t answer/)).toBeNull();
});

it("keeps words that another box of the app handed over in the field, and shows no bubble for them", async () => {
  const { calls } = chat({ selected: "codex", problem: codex });
  await screen.findByText(cannot);
  act(() => queueDurableSend(pip, "What is on today?", "typed"));
  expect(await screen.findByDisplayValue("What is on today?")).toBeVisible();
  await new Promise((done) => setTimeout(done, 50));
  expect(screen.queryByText("What is on today?", { selector: "p" })).toBeNull();
  expect(calls.filter(({ url, method }) => method === "POST" && url.includes("/heinzel/chat"))).toEqual([]);
});

it.each(["meanwhile", "outbox"])("loses nothing that was already sent and still waits (%s)", async (where) => {
  const nothing = { text: "", pending: null, agentPending: null, checkInRequest: null };
  const waiting = [{ request_id: "waits-1", message: "Sent a moment ago", at: new Date().toISOString() }];
  const kept = { version: 1, session_id: pip, saved_at: Date.now(), ...nothing, [where]: waiting };
  sessionStorage.setItem(DRAFT_PREFIX + pip, JSON.stringify(kept));
  const { calls } = chat({ selected: "codex", problem: codex, ready: false });
  expect(await screen.findByText(cannot)).toBeVisible();
  expect(screen.getByText("Sent a moment ago")).toBeVisible();
  expect(screen.getByText("Waiting for you")).toBeVisible();
  expect(screen.getByRole("button", { name: "Send now" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Take back" })).toBeEnabled();
  expect(JSON.stringify({ ...sessionStorage })).toContain("Sent a moment ago");
  expect(calls.filter(({ url }) => url.endsWith("/heinzel/chat"))).toHaveLength(0);
});
