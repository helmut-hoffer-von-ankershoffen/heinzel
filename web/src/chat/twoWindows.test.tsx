// Two windows, or a computer and a phone, on one chat: whoever writes while an answer runs elsewhere can send it as the
// first window can, and no message is called unanswered once the record has its answer.
import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { forgetThings, setFirst } from "@/chat/add/things";
import * as recorder from "@/chat/voice/record";
import * as voice from "@/chat/voice/server";
import { shell } from "@/test/fixtures";
import { ownComputer } from "@/test/ownComputer";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessionId = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";

beforeEach(ownComputer);
afterEach(() => {
  cleanup();
  forgetThings();
  sessionStorage.clear();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

/** Another window of this browser says that something changed, so this one reads the record anew. */
function tellOthers() {
  const channel = new BroadcastChannel("hz.heinzel");
  channel.postMessage({ ids: null });
  setTimeout(() => channel.close(), 50);
}

type Row = { id: string; seq: number; role: string; text: string; at: string; turn_id?: string };

const file = { ...{ kind: "text", bytes: 9, says: "", preview: "", sent: false, here: true, change: false } };
const [plants, soil] = [
  { ...file, id: "thing-1", name: "Plants.txt" },
  { ...file, id: "thing-2", name: "Soil.txt" },
];

/** An hz in whose chat another window has just sent “from the phone”, and its answer runs until `ends`. */
function phoneAsks({ stateIsSlow = false, stateLags = false, refuses = "" } = {}) {
  const at = new Date().toISOString();
  const rows: Row[] = [{ id: "phone", seq: 1, role: "user", text: "from the phone", at }];
  const sent: { request_id: string; message: string; when_busy: string }[] = [];
  const asked: string[] = [];
  let release = () => {};
  const read = new Promise<void>((done) => {
    release = done;
  });
  const answers = (id: string) =>
    rows.push({
      id: `reply-${id}`,
      seq: rows.length + 1,
      role: "assistant",
      text: `Answer to ${id}.`,
      at,
      turn_id: `turn-${id}`,
    });
  const isOver = (id: string) => rows.some((row) => row.id === `reply-${id}`);
  mockApi({
    ...shell,
    "/api/heinzel/files": { files: [plants, soil] },
    "/api/heinzel/session": () => ({
      session_id: sessionId,
      name: "Bruno",
      profile_revision: 1,
      state: "awake",
      last_seq: rows.length,
      messages: rows.map((row) => ({ status: "completed", ...row })),
      queue_head:
        rows.filter((row) => row.role === "user" && !isOver(row.id)).map((row) => ({ status: "pending", ...row }))[0] ??
        null,
    }),
    "/api/heinzel/chat-turn-state": async (request: Request) => {
      const request_id = new URL(request.url).searchParams.get("request_id") ?? "";
      if (stateIsSlow) await read;
      const over = !stateLags && isOver(request_id);
      const running = request_id === "phone" && !over;
      const status = over ? "completed" : running ? "unresolved" : "pending";
      return { session_id: sessionId, request_id, turn_id: `turn-${request_id}`, status, running, tools: 0 };
    },
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.json();
      sent.push(body);
      rows.push({ id: body.request_id, seq: rows.length + 1, role: "user", text: body.message, at });
      return {
        session_id: sessionId,
        request_id: body.request_id,
        disposition: "accepted",
        inbox_position: rows.length,
      };
    },
    "/api/stream/heinzel/answer-chat": async (request: Request) => {
      const { request_id } = await request.json();
      asked.push(request_id);
      if (refuses) return { status: 400, body: { error: refuses } };
      return new Promise(() => {});
    },
  });
  return {
    sent,
    asked,
    answers,
    release,
    reread: () => act(async () => tellOthers()),
  };
}

const field = () => screen.findByRole("textbox", { name: "Message Bruno" });
const enters = async (words: string) => {
  const box = await field();
  await waitFor(() => expect(box).toBeEnabled());
  expect(box).not.toHaveAttribute("readonly");
  fireEvent.change(box, { target: { value: words } });
  fireEvent.keyDown(box, { key: "Enter" });
};

it("writes and sends while the answer of another window runs, and hz takes it in", async () => {
  const hz = phoneAsks();
  renderAt(`/?chat=${sessionId}`);
  await screen.findByText("from the phone");
  await enters("and a red one");
  await waitFor(() =>
    expect(hz.sent.map((each) => [each.message, each.when_busy])).toEqual([["and a red one", "steer"]]),
  );
  expect(await field()).toHaveValue("");
  expect(hz.asked).toEqual([]); // it waits for the answer that runs, and is not asked for beside it
  hz.answers("phone");
  await hz.reread();
  await waitFor(() => expect(hz.asked).toEqual([hz.sent[0]?.request_id])); // nobody took it in: it is answered next
});

it("remembers an Enter that comes before it is known how the other answer stands", async () => {
  const hz = phoneAsks({ stateIsSlow: true });
  renderAt(`/?chat=${sessionId}`);
  await screen.findByText("from the phone");
  await enters("and a red one");
  expect(hz.sent).toEqual([]);
  hz.release();
  await waitFor(() => expect(hz.sent.map((each) => each.message)).toEqual(["and a red one"]));
  expect(hz.sent).toHaveLength(1);
});

it("takes such a message out of the field at once, and nothing typed or dictated joins it", async () => {
  const hz = phoneAsks({ stateIsSlow: true });
  const { unmount } = renderAt(`/?chat=${sessionId}`);
  await screen.findByText("from the phone");
  await enters("and a red one");
  expect(await field()).toHaveValue("");
  expect(screen.getByText("and a red one")).toBeInTheDocument();
  expect(screen.getByText("Queued · after the one above")).toBeInTheDocument();
  await enters("then a blue one");
  fireEvent.change(await field(), { target: { value: "half a" } });
  unmount(); // and loaded anew
  renderAt(`/?chat=${sessionId}`);
  expect(await field()).toHaveValue("half a");
  expect(await screen.findAllByText("Waiting for you")).toHaveLength(2);
  hz.release();
  await screen.findByRole("button", { name: "Stop" });
  expect(hz.sent).toEqual([]); // loaded anew, they go when the person says so
  fireEvent.click(screen.getByRole("button", { name: "Send now" }));
  await waitFor(() => expect(hz.sent.map((each) => each.message)).toEqual(["and a red one", "then a blue one"]));
  expect(new Set(hz.sent.map((each) => each.request_id)).size).toBe(2);
  expect(await field()).toHaveValue("half a");
});

it("shows a file of a waiting message in one place after a reload, and one of the next message above the field", async () => {
  const waits = { request_id: "waits-1", message: "Read this list", at: new Date().toISOString(), things: [plants] };
  const kept = { version: 1, session_id: sessionId, text: "", pending: null, agentPending: null, checkInRequest: null };
  sessionStorage.setItem(`hz.durable.composer.${sessionId}`, JSON.stringify({ ...kept, outbox: [waits] }));
  localStorage.setItem(`hz.chat.things.${sessionId}`, "1"); // `soil` was added after it; hz counts both as unsent
  const hz = phoneAsks({ stateIsSlow: true });
  renderAt(`/?chat=${sessionId}`);
  const row = await screen.findByRole("list", { name: "Goes with your message" });
  await waitFor(() => expect(row).not.toHaveTextContent("Plants.txt"));
  expect(row).toHaveTextContent("Soil.txt");
  expect(screen.getAllByText("Plants.txt")).toHaveLength(1);
  hz.release();
  await screen.findByRole("button", { name: "Stop" });
  fireEvent.click(screen.getByRole("button", { name: "Send now" }));
  await waitFor(() => expect(hz.sent).toEqual([expect.objectContaining({ things: ["thing-1"] })]));
  expect(row).toHaveTextContent("Soil.txt");
});

it("sends a message with a connector beside another window's answer, and does not leave it in the field", async () => {
  const hz = phoneAsks();
  renderAt(`/?chat=${sessionId}`);
  await screen.findByRole("button", { name: "Stop" });
  act(() => setFirst(sessionId, { place: "mcp-0a", name: "Tickets", isNew: false }));
  await enters("What is open?");
  await waitFor(() => expect(hz.sent.map((each) => each.when_busy)).toEqual(["follow_up"]));
  expect(await field()).toHaveValue("");
});

it("lands a dictated text in the field, never in the message that waits", async () => {
  let heard: (words: { text: string }) => void = () => {};
  vi.spyOn(voice, "hearing").mockResolvedValue({ ready: true, most_seconds: 120, languages: ["en"], missing: [] });
  vi.spyOn(voice, "hear").mockReturnValue(
    new Promise((done) => {
      heard = done;
    }),
  );
  vi.spyOn(recorder, "canRecord").mockReturnValue(true);
  vi.spyOn(recorder, "forHz").mockResolvedValue("A".repeat(50_000));
  const recording = { level: () => 0.5, finish: async () => new Blob(["sound"]), discard: () => {} };
  vi.spyOn(recorder, "record").mockResolvedValue(recording);
  vi.spyOn(navigator, "languages", "get").mockReturnValue(["en-GB"]);
  const hz = phoneAsks({ stateIsSlow: true });
  renderAt(`/?chat=${sessionId}`);
  await screen.findByText("from the phone");
  fireEvent.click(await screen.findByRole("button", { name: "Speak" }));
  fireEvent.click(await screen.findByRole("button", { name: "Done speaking" }));
  await waitFor(() => expect(voice.hear).toHaveBeenCalled());
  await enters("and a red one"); // while the Mac still turns the sound into words
  await act(async () => heard({ text: "at five" }));
  await waitFor(async () => expect(await field()).toHaveValue("at five"));
  fireEvent.keyDown(await field(), { key: "Enter" });
  expect(await field()).toHaveValue("");
  hz.release();
  await waitFor(() => expect(hz.sent.map((each) => each.message)).toEqual(["and a red one", "at five"]));
});

it("drops the line of a message as soon as the record has its answer", async () => {
  const hz = phoneAsks({ refuses: "Something was in the way" });
  hz.answers("phone");
  renderAt(`/?chat=${sessionId}`);
  await screen.findByText("from the phone");
  await enters("make it red");
  expect(await screen.findByText(/Something was in the way/)).toBeVisible();
  hz.answers(hz.sent[0]?.request_id ?? "");
  await hz.reread();
  await waitFor(() => expect(screen.queryByText(/Something was in the way/)).toBeNull());
  expect(await field()).toBeEnabled();
});

it("sends the next message as one of its own once the record has the answer, before its state is read anew", async () => {
  const at = new Date().toISOString();
  const pending = { request_id: "phone", message: "from the phone", at, accepted: true };
  const kept = { version: 1, session_id: sessionId, text: "", pending, agentPending: null, checkInRequest: null };
  sessionStorage.setItem(`hz.durable.composer.${sessionId}`, JSON.stringify(kept)); // this window asked, and was reloaded
  const hz = phoneAsks({ stateLags: true });
  renderAt(`/?chat=${sessionId}`);
  await waitFor(() => expect(document.querySelector("[data-working-line]")).toBeInTheDocument());
  hz.answers("phone");
  await hz.reread();
  await screen.findByText("Answer to phone.");
  await enters("and a red one");
  await waitFor(() => expect(hz.sent.map((each) => each.message)).toEqual(["and a red one"]));
  await waitFor(() => expect(hz.asked).toEqual([hz.sent[0]?.request_id])); // its answer is streamed to this window
  expect(screen.queryByText("Will be read at the next step")).toBeNull();
});
