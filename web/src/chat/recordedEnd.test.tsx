// The record can have the answer before the request for it says so: a phone that slept, or a stream that went silent.
// The chat reads the record then, and nothing says that the Heinzel is still at it.

import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { keys } from "@/api/keys";
import { base } from "@/test/chat";
import { dataRights } from "@/test/dataRights";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = "2026-11-14T09:00:00Z";

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

it("takes the Working line away and frees the field once the record has the answer", async () => {
  const messages: object[] = [];
  mockApi({
    ...base,
    ...dataRights(helmi),
    "/api/system/runner/chat/heinzel-actions": () => [],
    "/api/heinzel/sessions": {
      sessions: [{ session_id: helmi, name: "Helmi", state: "awake", last_seq: 1, updated_at: at }],
    },
    "/api/heinzel/session": () => ({ session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [...messages] }),
    "/api/heinzel/chat": async (request: Request) => {
      const { request_id, message } = await request.json();
      messages.push({ id: request_id, seq: 1, at, role: "user", text: message, status: "pending" });
      return { session_id: helmi, request_id, disposition: "queued", inbox_position: 1 };
    },
    // It tells the turn and the words, records the answer, and then says nothing more.
    "/api/stream/heinzel/answer-chat": () => {
      const frames = `event: turn\ndata: {"turn":"t2"}\n\nevent: text\ndata: {"text":"Two days are sorted."}\n\n`;
      const body = new ReadableStream<Uint8Array>({
        start: (controller) => controller.enqueue(new TextEncoder().encode(frames)),
      });
      return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
    },
  });
  const { client } = renderAt(`/doctor?chat=${helmi}`);
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  const user = userEvent.setup();
  await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
  await user.type(panel.getByLabelText("Message Helmi"), "Sort my week");
  await user.click(panel.getByRole("button", { name: "Send" }));
  await panel.findByText("Writing the answer");

  const asked = messages[0] as { status: string };
  asked.status = "completed";
  messages.push({
    id: "a2",
    seq: 2,
    at,
    role: "assistant",
    text: "Two days are sorted.",
    status: "completed",
    turn_id: "t2",
  });
  await act(() => client.invalidateQueries({ queryKey: keys.heinzel.session(helmi) }));

  await waitFor(() => expect(document.querySelector("[data-working-line]")).toBeNull());
  expect(panel.queryByRole("button", { name: "Stop" })).toBeNull();
  await user.type(panel.getByLabelText("Message Helmi"), "And the next one");
  expect(panel.getByRole("button", { name: "Send" })).toBeEnabled();
  expect(panel.getAllByText("Two days are sorted.")).toHaveLength(1);
});
