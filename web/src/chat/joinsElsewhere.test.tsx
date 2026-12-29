// An answer that runs can be spoken to from every window: one that did not ask for it, and one that was loaded anew.
// The words go the way of words sent while an answer is on its way (meanwhile.ts); this window asks for no answer.
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { shell } from "@/test/fixtures";
import { ownComputer } from "@/test/ownComputer";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessionId = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = "2026-11-14T09:00:00Z";
const asked = { id: "req-1", seq: 1, role: "user", text: "Sort my week", at, status: "completed" };

beforeEach(ownComputer);
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function server(state: object) {
  const messages: object[] = [asked];
  const now = { state };
  const { calls } = mockApi({
    ...shell,
    "/api/heinzel/session": () => ({
      ...{ session_id: sessionId, name: "Bruno", profile_revision: 1, messages: [...messages], queue_head: asked },
    }),
    "/api/heinzel/chat": async (request: Request) => {
      const { request_id, message } = await request.clone().json();
      messages.push({ ...asked, id: request_id, seq: messages.length + 1, text: message });
      return { session_id: sessionId, request_id, disposition: "accepted", inbox_position: messages.length };
    },
    "/api/heinzel/chat-turn-state": () => ({
      ...{ session_id: sessionId, request_id: "req-1", turn_id: "own", tools: 0, ...now.state },
    }),
  });
  const to = (path: string) => calls.filter(({ url }) => new URL(url).pathname.endsWith(path));
  return { now, to };
}
const runs = { status: "unresolved", running: true };
const box = () => screen.findByLabelText(/^Message /);

it.each(["another window", "after a reload"])("takes words for the answer that runs (%s)", async (where) => {
  if (where === "after a reload")
    localStorage.setItem(
      `hz.durable.composer.${sessionId}`,
      JSON.stringify({
        ...{ version: 1, session_id: sessionId, text: "", agentPending: null, checkInRequest: null },
        pending: { request_id: "req-1", message: "Sort my week", accepted: true },
      }),
    );
  const { to } = server(runs);
  renderAt(`/?chat=${sessionId}`);
  const field = await box();
  await waitFor(() => expect(field).toBeEnabled());
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  expect(panel.getByRole("button", { name: "Stop" })).toBeInTheDocument();
  fireEvent.change(field, { target: { value: "Leave Friday free" } });
  fireEvent.keyDown(field, { key: "Enter" });
  expect(await panel.findByText("Will be read at the next step")).toBeInTheDocument();
  expect(field).toHaveValue("");
  expect(to("/heinzel/chat")).toHaveLength(1);
  expect(await to("/heinzel/chat")[0]?.json()).toMatchObject({ message: "Leave Friday free", when_busy: "steer" });
  expect(to("/answer-chat")).toHaveLength(0);
});

it("takes none where nobody knows whether the answer still runs", async () => {
  const { to } = server({ status: "unresolved", running: false });
  renderAt(`/?chat=${sessionId}`);
  await waitFor(() => expect(to("/chat-turn-state").length).toBeGreaterThan(0));
  expect(await screen.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  expect(screen.queryByText("thinks …")).toBeNull();
});
