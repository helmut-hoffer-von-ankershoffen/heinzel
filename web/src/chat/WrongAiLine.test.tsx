import { screen, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";
import { renderPage } from "@/test/heinzelPage";
import { pip } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { DurableSession } from "./DurableSession";

const runs_as = { provider: null, model: "a", effort: null, level: null };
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
}: {
  selected: string | null;
  provider?: string | null;
  problem?: string | null;
  limit?: string | null;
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
        option("claude-code", "Claude Code"),
        option("codex", "Codex", false),
        option("acme", "Acme"),
        option("keyed", "Keyed", true, "not signed in"),
      ],
      uses: [],
    },
  });
  renderPage(<DurableSession sessionId={pip} onClose={() => {}} />);
  return api;
}

const settings = `/heinzel/${pip}?settings=ai`;
const codex = "Heinzels can't work through Codex yet. Choose another AI in Settings, AI.";
const own = "Heinzels can't work through Codex yet. Choose another AI on this Heinzel's page.";
const none = "No AI is chosen yet. Choose one in Settings, AI.";
const spent = "This Heinzel has reached your limit of $10.00 a month. It goes on next month, or when you raise it.";
const month = "heinzel.session_max_usd";
const keyless = "Keyed has no key yet. Add one in Settings, AI.";

it.each([
  [{ selected: "codex", problem: codex }, "Open Settings, AI", settings],
  [{ selected: null, problem: none }, "Open Settings, AI", settings],
  [{ selected: "claude-code", provider: "codex", problem: own }, "Choose another AI", `/heinzel/${pip}`],
  [{ selected: "keyed", problem: keyless }, "Open Settings, AI", settings],
  [{ selected: "claude-code", provider: "keyed", problem: keyless }, "Open Settings, AI", settings], // signed in to there
  [{ selected: "gone", problem: codex }, "Open Settings, AI", settings], // its plugin was removed
  [{ selected: "acme", problem: spent, limit: month }, "Change the limit", `/heinzel/${pip}?settings=&q=${month}`],
])("says before anybody types that no message can be answered: %j", async (given, press, where) => {
  chat(given);
  expect(await screen.findByText(given.problem)).toBeVisible();
  expect(screen.getByRole("link", { name: press })).toHaveAttribute("href", where);
  expect(screen.getByRole("textbox", { name: "Message Pip" })).toBeEnabled();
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
  expect(screen.queryByRole("link", { name: /Open Settings, AI|Choose another AI/ })).toBeNull();
});
