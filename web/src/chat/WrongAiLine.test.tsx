import { screen, waitFor } from "@testing-library/react";
import { expect, it } from "vitest";
import { renderPage } from "@/test/heinzelPage";
import { pip } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { DurableSession } from "./DurableSession";

const runs_as = { provider: null, model: "a", effort: null, level: null };
const option = (name: string, title: string, core_engine = false) => ({ name, title, core_engine, models: [] });

/** Pip's chat with the AI this hz uses, and the one set on Pip itself. */
function chat({
  selected,
  provider = null,
  works = false,
}: {
  selected: string | null;
  provider?: string | null;
  works?: boolean;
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
      runs_as: works ? runs_as : null,
      problem: works ? null : "The selected AI access is not the supported Claude Code subscription",
    },
    "/api/ai/access/list": {
      selected,
      options: [option("claude-code", "Claude Code"), option("codex", "Codex"), option("acme", "Acme", true)],
      uses: [],
    },
  });
  renderPage(<DurableSession sessionId={pip} onClose={() => {}} />);
  return api;
}

it.each([
  [
    { selected: "codex" },
    "Heinzels work through Claude Code for now. This hz uses Codex.",
    `/heinzel/${pip}?settings=ai`,
  ],
  [
    { selected: null },
    "Heinzels work through Claude Code for now. This hz uses no AI yet.",
    `/heinzel/${pip}?settings=ai`,
  ],
  [
    { selected: "claude-code", provider: "codex" },
    "Heinzels work through Claude Code for now. This Heinzel is set to Codex.",
    `/heinzel/${pip}`,
  ],
])("says before anybody types that Heinzels can't work through this AI: %j", async (given, words, where) => {
  chat(given);
  expect(await screen.findByText(words)).toBeVisible();
  expect(screen.getByRole("link", { name: "Choose Claude Code" })).toHaveAttribute("href", where);
  expect(screen.getByRole("textbox", { name: "Message Pip" })).toBeEnabled();
});

it.each([
  { selected: "claude-code", works: true },
  { selected: "acme", works: true },
  { selected: "claude-code" }, // another reason, such as an exact model it can't be held to
  { selected: "acme" },
])("says nothing of it where that is not the reason: %j", async (given) => {
  const { calls } = chat(given);
  await screen.findByRole("textbox", { name: "Message Pip" });
  await waitFor(() => expect(calls.some(({ url }) => url.includes("/ai/access/list"))).toBe(true));
  expect(screen.queryByText(/Heinzels work through/)).toBeNull();
});
