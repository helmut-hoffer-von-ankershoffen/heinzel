// What was added goes with the message in the whole chat page: a photo alone is a message, its bubble shows it before and
// after hz recorded it, one that hz never got gives its things back, and a picked connector goes along once.
import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { base } from "@/test/chat";
import { dataRights } from "@/test/dataRights";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { forgetThings, setFirst, setTiles, tileOf } from "./things";
import type { Thing } from "./types";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = "2026-12-26T09:00:00Z";
const bed: Thing = {
  ...{ id: "one", kind: "picture", name: "Garden bed.jpg", bytes: 482_000, preview: "abc" },
  ...{ says: "", sent: false, here: true, change: false, width: 4, height: 3 },
};

function server({ refuses = false } = {}) {
  const messages: object[] = [];
  const sent: Record<string, unknown>[] = [];
  mockApi({
    ...base,
    "/api/system/runner/chat/heinzel-actions": () => [],
    ...dataRights(helmi),
    "/api/heinzel/adding": { status: 404, body: { error: "not here" } },
    "/api/heinzel/sessions": {
      sessions: [{ session_id: helmi, name: "Helmi", state: "awake", last_seq: 1, updated_at: at }],
    },
    "/api/heinzel/session": () => ({
      ...{ session_id: helmi, heinzel_id: helmi, name: "Helmi", messages, queue_head: null },
    }),
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.clone().json();
      sent.push(body);
      if (refuses) return { status: 503, body: { error: "hz is being updated." } };
      const things = body.things ? { things: [{ ...bed, preview: "", sent: true }] } : {};
      messages.push({ id: body.request_id, seq: messages.length + 1, role: "user", text: body.message, at, ...things });
      return { session_id: helmi, request_id: body.request_id, disposition: "accepted", inbox_position: 1 };
    },
    "/api/heinzel/answer-chat": async (request: Request) => {
      const { request_id } = await request.clone().json();
      const message = { id: `a-${request_id}`, seq: messages.length + 1, role: "assistant", text: "It is dry.", at };
      messages.push(message);
      return { session_id: helmi, request_id, message };
    },
    // hz never got it.
    "/api/heinzel/chat-turn-state": { status: 404, body: { error: "There is no such message." } },
  });
  return sent;
}
const opened = async () => {
  renderAt(`/doctor?chat=${helmi}`);
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
  return panel;
};

afterEach(() => {
  cleanup();
  forgetThings();
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

it("sends a photo without a word, and shows it in the bubble from the press on", async () => {
  const sent = server();
  const panel = await opened();
  expect(panel.getByRole("button", { name: "Send" })).toBeDisabled();
  act(() => setTiles(helmi, () => [tileOf(bed)]));
  await userEvent.click(panel.getByRole("button", { name: "Send" }));
  expect(await panel.findByRole("button", { name: /Look at.*Garden bed\.jpg/ })).toBeInTheDocument();
  expect(panel.queryByRole("list", { name: "Goes with your message" })).not.toBeInTheDocument();
  expect(await panel.findByText("It is dry.")).toBeInTheDocument();
  expect(sent[0]).toMatchObject({ message: "", things: ["one"] });
  expect(panel.getAllByRole("list", { name: "Sent with this message" })).toHaveLength(1);
});

it("sends the picked connector along once", async () => {
  const sent = server();
  const panel = await opened();
  act(() => setFirst(helmi, { place: "known:pubmed", name: "PubMed" }));
  expect(panel.getByText("with PubMed")).toBeInTheDocument();
  await userEvent.type(panel.getByLabelText("Message Helmi"), "Black spots on roses?{Enter}");
  expect(await panel.findByText("It is dry.")).toBeInTheDocument();
  expect(panel.queryByText("with PubMed")).not.toBeInTheDocument();
  await userEvent.type(panel.getByLabelText("Message Helmi"), "And mildew?{Enter}");
  await waitFor(() => expect(sent).toHaveLength(2));
  expect(sent.map((body) => body.place_first)).toEqual(["known:pubmed", undefined]);
});

it("keeps the photo with a message that didn't go through, and gives it back when one leaves that", async () => {
  server({ refuses: true });
  const panel = await opened();
  act(() => setTiles(helmi, () => [tileOf(bed)]));
  await userEvent.type(panel.getByLabelText("Message Helmi"), "Is it dry?");
  await userEvent.click(panel.getByRole("button", { name: "Send" }));
  await userEvent.click(await panel.findByRole("button", { name: "Leave it" }));
  const row = await panel.findByRole("list", { name: "Goes with your message" });
  expect(row).toHaveTextContent("Garden bed.jpg");
  expect(panel.getByLabelText("Message Helmi")).toHaveValue("Is it dry?");
});
