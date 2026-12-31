// A character typed while an unrelated commit lands stays in the field (bead 3z3q), one case per field.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { AgentProposal } from "@/chat/AgentProposal";
import { ConnectedReadSetReview } from "@/chat/ConnectedReadSetReview";
import { DurableSession } from "@/chat/DurableSession";
import { ScheduledNotificationConsent } from "@/chat/ScheduledNotificationConsent";
import { SkillDraftPanel } from "@/chat/SkillDraftPanel";
import { StableTextarea } from "@/components/StableInput";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { typeDuringCommit } from "@/test/typing";

const session = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
afterEach(() => sessionStorage.clear());

/** Render `node()` and hand back a commit that renders it again, as an unrelated state change does. */
function showWithCommit(node: () => ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const at = () => (
    <QueryClientProvider client={client}>
      <MemoryRouter>{node()}</MemoryRouter>
    </QueryClientProvider>
  );
  const view = render(at());
  return () => view.rerender(at());
}

it("keeps new letters when the previous input event's value commits", () => {
  const onValue = vi.fn();
  const draft = (value: string) => (
    <StableTextarea aria-label="What should Helmi do?" value={value} onValue={onValue} />
  );
  const { rerender } = render(draft("Water the plants"));
  const words = screen.getByRole("textbox", { name: "What should Helmi do?" });
  typeDuringCommit(words, "Water the plants ", () => {});
  expect(onValue).toHaveBeenLastCalledWith("Water the plants ");
  typeDuringCommit(words, "Water the plants today", () => rerender(draft("Water the plants ")));
  expect(words).toHaveValue("Water the plants today");
  expect(onValue).toHaveBeenLastCalledWith("Water the plants today");
  rerender(draft("Water the plants tomorrow"));
  expect(words).toHaveValue("Water the plants tomorrow");
});

it("keeps the picked source operation and its typed arguments", async () => {
  mockApi({
    "/api/heinzel/connected-read-set-context": { session_id: session, owner: "owner" },
    "/api/heinzel/connected-read-set-proposal": { status: 404, body: {} },
    "/api/heinzel/latest-source-set-suggestion-view": () => null,
    "/api/heinzel/connected-read-options": [{ capability: "calendar", method: "events", provider: "fixture" }],
  });
  const commit = showWithCommit(() => <ConnectedReadSetReview sessionId={session} />);
  const operation = await screen.findByLabelText("Read operation");
  await screen.findByRole("option", { name: /calendar\.events/ });
  typeDuringCommit(operation, "calendar.events", commit);
  expect(operation).toHaveValue("calendar.events");
  const args = screen.getByLabelText("Fixed arguments (JSON)");
  typeDuringCommit(args, '{"id":"a"}', commit);
  expect(args).toHaveValue('{"id":"a"}');
});

it("keeps what is typed into the chat composer", async () => {
  mockApi({ ...shell, "/api/heinzel/session": { session_id: session, name: "Fixture", messages: [] } });
  const client = queryClient();
  const at = () => (
    <Providers client={client}>
      <MemoryRouter>
        <DurableSession sessionId={session} onClose={() => {}} />
      </MemoryRouter>
    </Providers>
  );
  const view = render(at());
  const composer = await screen.findByLabelText(/^Message /);
  await waitFor(() => expect(composer).toBeEnabled());
  typeDuringCommit(composer, "Hallo", () => view.rerender(at()));
  expect(composer).toHaveValue("Hallo");
  expect(screen.getByRole("button", { name: "Send" })).toBeEnabled();
});

it("keeps what is typed into the skill draft fields", async () => {
  mockApi({});
  const commit = showWithCommit(() => <SkillDraftPanel sessionId={session} />);
  fireEvent.click(screen.getByText("Skill draft"));
  const scope = screen.getByLabelText("Requested sharing scope");
  typeDuringCommit(scope, "team", commit);
  expect(scope).toHaveValue("team");
  fireEvent.click(screen.getByRole("button", { name: "Add supporting file" }));
  const file = within(screen.getByRole("group", { name: "File 2" }));
  for (const field of [
    screen.getByLabelText("Open a saved draft by ID"),
    screen.getByLabelText("Skill name"),
    screen.getByRole("combobox", { name: "Scope reference" }),
    file.getByLabelText("Path"),
    file.getByLabelText("Contents"),
  ]) {
    typeDuringCommit(field, "abc", commit);
    expect(field).toHaveValue("abc");
  }
});

it("keeps what is typed into the proposal terms and shows the saved ones", async () => {
  mockApi({
    "/api/heinzel/latest-scheduled-agent-proposal": {
      session_id: session,
      request_id: "proposal",
      revision: 1,
      based_on_revision: 0,
      contract: "Keep the report current.",
      max_usd: 0.2,
      timeout_seconds: 45,
      permitted_tools: [],
      status: "proposed",
      preview_sha256: "a".repeat(64),
    },
  });
  const commit = showWithCommit(() => <AgentProposal sessionId={session} />);
  const contract = await screen.findByLabelText("Instructions");
  const budget = screen.getByLabelText("Maximum USD per turn");
  const timeout = screen.getByLabelText("Timeout in seconds");
  expect(contract).toHaveValue("Keep the report current.");
  expect(budget).toHaveValue(0.2);
  expect(timeout).toHaveValue(45);
  typeDuringCommit(contract, "Keep the report current. Daily.", commit);
  expect(contract).toHaveValue("Keep the report current. Daily.");
  typeDuringCommit(budget, "0.25", commit);
  expect(budget).toHaveValue(0.25);
  typeDuringCommit(timeout, "60", commit);
  expect(timeout).toHaveValue(60);
});

it("keeps what is typed into the notification limits", () => {
  const onMode = vi.fn();
  const onMax = vi.fn();
  const onCooldown = vi.fn();
  const commit = showWithCommit(() => (
    <ScheduledNotificationConsent
      enabled
      maxPer24h={1}
      cooldown={3600}
      disabled={false}
      mode="topic"
      itemAvailable
      revisionAvailable={false}
      onMode={onMode}
      onEnabled={() => {}}
      onMax={onMax}
      onCooldown={onCooldown}
    />
  ));
  typeDuringCommit(screen.getByLabelText("Notification deduplication"), "item", commit);
  expect(onMode).toHaveBeenLastCalledWith("item");
  typeDuringCommit(screen.getByLabelText("Maximum attempts per rolling 24 hours"), "12", commit);
  expect(onMax).toHaveBeenLastCalledWith(12);
  typeDuringCommit(screen.getByLabelText("Same-topic cooldown (seconds)"), "7200", commit);
  expect(onCooldown).toHaveBeenLastCalledWith(7200);
});
