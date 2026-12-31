// Words nobody had read at a Stop, over a reload and on another device (ADR 0157): the tests of a reviewer. Made up.
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setFirst } from "@/chat/add/things";
import { frame } from "@/test/chat";
import { shell } from "@/test/fixtures";
import { ownComputer } from "@/test/ownComputer";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessionId = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = "2026-11-14T09:00:00Z";
type Row = { id: string; seq: number; role: string; text: string; took_in?: string; heard_in?: string };

beforeEach(ownComputer);
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

/** `refuses`: hz does not take what is sent in between. `drops`: it does, and its word about that gets lost once. */
function server({ refuses = false, drops = false } = {}) {
  const sent: { request_id: string; message: string; when_busy: string }[] = [];
  const answered: string[] = [];
  const leaves: string[] = [];
  const messages: Row[] = [];
  let say: (event: string, data: object) => void = () => {};
  let end: (ending?: string) => void = () => {};
  const add = (row: Omit<Row, "seq">) => messages.push({ ...row, seq: messages.length + 1 });
  mockApi({
    ...shell,
    "/api/heinzel/session": () => ({
      session_id: sessionId,
      name: "Bruno",
      profile_revision: 1,
      messages: messages.map((row) => ({ at, status: "completed", ...row })),
      queue_head:
        messages
          .filter((row) => row.role === "user" && !leaves.includes(row.id))
          .filter((row) => !messages.some((each) => each.id === `reply-${row.id}` || each.took_in === row.id))
          .map((row) => ({ at, status: "completed", ...row }))[0] ?? null,
    }),
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.json();
      if (refuses && body.when_busy === "steer") return { status: 503, body: { error: "busy" } };
      const again = sent.some((each) => each.request_id === body.request_id);
      sent.push(body);
      if (again)
        return { session_id: sessionId, request_id: body.request_id, disposition: "accepted", inbox_position: 2 };
      add({ id: body.request_id, role: "user", text: body.message });
      if (drops && body.when_busy === "steer") throw new TypeError("Load failed");
      return {
        session_id: sessionId,
        request_id: body.request_id,
        disposition: "accepted",
        inbox_position: messages.length,
      };
    },
    "/api/heinzel/stop-chat-turn": () => ({ session_id: sessionId, finishing: [] }),
    "/api/heinzel/chat-turn-state": (request: Request) => {
      const request_id = new URL(request.url).searchParams.get("request_id") ?? "";
      const over = messages.some((each) => each.id === `reply-${request_id}` || each.took_in === request_id);
      const status = leaves.includes(request_id) ? "abandoned" : over ? "completed" : "pending";
      return { session_id: sessionId, request_id, status, running: false, tools: 0 };
    },
    "/api/heinzel/abandon-chat-turn": async (request: Request) => {
      const { request_id } = await request.json();
      leaves.push(request_id);
      return { session_id: sessionId, request_id, status: "abandoned" };
    },
    "/api/stream/heinzel/answer-chat": async (request: Request) => {
      const { request_id } = await request.json();
      answered.push(request_id);
      return new Response(
        new ReadableStream({
          start(controller) {
            const write = (event: string, data: object) =>
              controller.enqueue(new TextEncoder().encode(frame(event, data)));
            say = write;
            end = (ending) => {
              const row = {
                ...(ending ? { ending } : {}),
                id: `reply-${request_id}`,
                role: "assistant",
                text: `Answer ${answered.length}`,
              };
              add(row);
              const message = { at, status: "completed", ...row, seq: messages.length };
              write("result", { data: { session_id: sessionId, request_id, message } });
              controller.close();
            };
            write("turn", { turn: "own" });
          },
        }),
        { headers: { "Content-Type": "text/event-stream" } },
      );
    },
  });
  return {
    sent,
    answered,
    leaves,
    messages,
    add,
    say: (event: string, data: object) => act(async () => say(event, data)),
    end: (ending?: string) => act(async () => end(ending)),
  };
}

const chat = async () => within(await screen.findByRole("complementary", { name: "Chat" }));
async function write(text: string) {
  const composer = await screen.findByLabelText(/^Message /);
  await waitFor(() => expect(composer).toBeEnabled());
  fireEvent.change(composer, { target: { value: text } });
  fireEvent.keyDown(composer, { key: "Enter" });
}
/** Asks for something, and says something more as soon as the answer has begun. */
async function sayMore(hz: ReturnType<typeof server>) {
  renderAt(`/?chat=${sessionId}`);
  await write("Sort my week");
  const panel = await chat();
  await panel.findByRole("button", { name: "Stop" });
  await waitFor(() => expect(hz.answered).toHaveLength(1));
  await write("Leave Friday free");
  return panel;
}

const field = () => screen.getByLabelText(/^Message /) as HTMLTextAreaElement;
const settle = (ms = 700) => act(async () => new Promise((done) => setTimeout(done, ms)));
const store = `hz.durable.composer.${sessionId}`;

describe("review: words nobody had read at a Stop", () => {
  it("S0 wait after the button, with what hz says waits first", async () => {
    const hz = server();
    const panel = await sayMore(hz);
    await panel.findByText("Will be read at the next step");
    fireEvent.click(panel.getByRole("button", { name: "Stop" }));
    await hz.end("stopped");
    await settle();
    expect(hz.answered).toHaveLength(1);
    expect(panel.getByText("Not read yet")).toBeInTheDocument();
    expect(field()).toBeEnabled();
  });

  it("S1 wait after Escape as after the button", async () => {
    const hz = server();
    const panel = await sayMore(hz);
    await panel.findByText("Will be read at the next step");
    fireEvent.keyDown(field(), { key: "Escape" });
    await settle(50);
    await hz.end("stopped");
    await settle();
    expect(hz.answered).toHaveLength(1);
    expect(panel.getByText("Not read yet")).toBeInTheDocument();
  });

  it("S2 wait when the Stop came from another window, the phone or the terminal", async () => {
    const hz = server();
    const panel = await sayMore(hz);
    await panel.findByText("Will be read at the next step");
    await hz.end("stopped");
    await settle();
    expect(hz.answered).toHaveLength(1);
  });

  it("S3 that were read before the Stop get no buttons, also after a reload", async () => {
    const hz = server();
    hz.add({ id: "one", role: "user", text: "Sort my week" });
    hz.add({ id: "two", role: "user", text: "Leave Friday free" });
    hz.add({ id: "short", role: "assistant", text: "Read while I worked.", took_in: "two", heard_in: "own" });
    hz.add({ id: "reply-one", role: "assistant", text: "Sorted" });
    const value = JSON.stringify({
      version: 1,
      session_id: sessionId,
      saved_at: Date.now(),
      text: "",
      pending: null,
      agentPending: null,
      checkInRequest: null,
      meanwhile: [{ request_id: "two", message: "Leave Friday free", at, accepted: true, steers: true, held: true }],
    });
    localStorage.setItem(store, value);
    sessionStorage.setItem(store, value);
    renderAt(`/?chat=${sessionId}`);
    const panel = await chat();
    expect(await panel.findByText("Read while it worked")).toBeInTheDocument();
    await settle();
    expect(panel.queryByRole("button", { name: "Send now" })).toBeNull();
  });

  it("S4 still wait after a reload, and the field is free", async () => {
    const hz = server();
    hz.add({ id: "one", role: "user", text: "Sort my week" });
    hz.add({ id: "two", role: "user", text: "Leave Friday free" });
    hz.add({ id: "reply-one", role: "assistant", text: "Sorted", ending: "stopped" } as never);
    const value = JSON.stringify({
      version: 1,
      session_id: sessionId,
      saved_at: Date.now(),
      text: "",
      pending: null,
      agentPending: null,
      checkInRequest: null,
      meanwhile: [{ request_id: "two", message: "Leave Friday free", at, accepted: true, steers: true, held: true }],
    });
    localStorage.setItem(store, value);
    sessionStorage.setItem(store, value);
    renderAt(`/?chat=${sessionId}`);
    const panel = await chat();
    await settle();
    expect(panel.getByText("Not read yet")).toBeInTheDocument();
    expect(hz.answered).toHaveLength(0);
    expect(field()).toBeEnabled();
    expect(panel.getByRole("button", { name: "Take back" })).toBeEnabled();
  });

  it("S5 two of them come back in their order, above what stands there", async () => {
    const hz = server();
    const panel = await sayMore(hz);
    await waitFor(() => expect(hz.sent).toHaveLength(2));
    await write("And Monday");
    await waitFor(() => expect(hz.sent).toHaveLength(3));
    fireEvent.click(panel.getByRole("button", { name: "Stop" }));
    await hz.end("stopped");
    fireEvent.change(field(), { target: { value: "Later" } });
    await waitFor(() => expect(panel.getByRole("button", { name: "Take back" })).toBeEnabled());
    expect(panel.getAllByRole("button", { name: "Take back" })).toHaveLength(1);
    fireEvent.click(panel.getByRole("button", { name: "Take back" }));
    await waitFor(() => expect(field()).toHaveValue("Leave Friday free\n\nAnd Monday\n\nLater"));
    await settle();
    expect(hz.answered).toHaveLength(1);
    expect(hz.leaves).toHaveLength(2);
  });

  it("S6 go first when something was written during the stopping", async () => {
    const hz = server();
    const panel = await sayMore(hz);
    await waitFor(() => expect(hz.sent).toHaveLength(2));
    fireEvent.click(panel.getByRole("button", { name: "Stop" }));
    await panel.findByText("Not read yet");
    fireEvent.change(field(), { target: { value: "Only Monday" } });
    fireEvent.keyDown(field(), { key: "Enter" });
    await settle(50);
    await hz.end("stopped");
    await waitFor(() => expect(hz.answered).toHaveLength(2));
    expect(hz.answered[1]).toBe(hz.sent[1]?.request_id);
    await waitFor(() => expect(hz.sent.some((each) => each.message === "Only Monday")).toBe(true));
    await hz.end();
    await settle();
    expect(field()).toHaveValue("");
    expect(new Set(hz.answered).size).toBe(hz.answered.length);
  });

  it("S7 go first when something with a thing beside it is written next, and each is sent once", async () => {
    const hz = server();
    const panel = await sayMore(hz);
    await waitFor(() => expect(hz.sent).toHaveLength(2));
    fireEvent.click(panel.getByRole("button", { name: "Stop" }));
    await hz.end("stopped");
    await panel.findByRole("button", { name: "Send now" });
    act(() => setFirst(sessionId, { place: "mcp-0a", name: "PubMed", isNew: false }));
    await write("What is new there?");
    await waitFor(() => expect(hz.answered).toHaveLength(2));
    expect(hz.answered[1]).toBe(hz.sent[1]?.request_id);
    await hz.end();
    await waitFor(() => expect(hz.answered).toHaveLength(3));
    await hz.end();
    await settle();
    expect(hz.sent.filter((each) => each.message === "What is new there?")).toHaveLength(1);
    expect(hz.sent.at(-1)).toMatchObject({ place_first: "mcp-0a", when_busy: "follow_up" });
    expect(field()).toHaveValue("");
  });

  it("S8 whose taking hz refused after the Stop say so once, and go nowhere", async () => {
    const hz = server({ refuses: true });
    const panel = await sayMore(hz);
    fireEvent.click(panel.getByRole("button", { name: "Stop" }));
    await panel.findByText("Not sent:");
    await hz.end("stopped");
    await settle();
    expect(panel.getAllByText("Leave Friday free")).toHaveLength(1);
    expect(field()).toHaveValue("");
    expect(hz.answered).toHaveLength(1);
    expect(panel.queryByText("Not read yet")).toBeNull();
  });

  it("S9 are said to be read when the Heinzel read them just before it stopped", async () => {
    const hz = server();
    const panel = await sayMore(hz);
    await waitFor(() => expect(hz.sent).toHaveLength(2));
    const id = hz.sent[1]?.request_id ?? "";
    fireEvent.click(panel.getByRole("button", { name: "Stop" }));
    await panel.findByText("Not read yet");
    hz.add({ id: "short", role: "assistant", text: "Read while I worked.", took_in: id, heard_in: "own" });
    await hz.say("heard", { turn: "own", request_id: id });
    await hz.end("stopped");
    expect(await panel.findByText("Read while it worked")).toBeInTheDocument();
    await settle();
    expect(panel.queryByRole("button", { name: "Send now" })).toBeNull();
    expect(hz.answered).toHaveLength(1);
  });

  it("S10 wait when this window was loaded anew during the answer, and the Stop came from the phone", async () => {
    const hz = server();
    hz.add({ id: "one", role: "user", text: "Sort my week" });
    hz.add({ id: "two", role: "user", text: "Leave Friday free" });
    hz.add({ id: "reply-one", role: "assistant", text: "Sor", ending: "stopped" } as never);
    const value = JSON.stringify({
      version: 1,
      session_id: sessionId,
      saved_at: Date.now(),
      text: "",
      agentPending: null,
      checkInRequest: null,
      pending: { request_id: "one", message: "Sort my week", at, accepted: true },
      meanwhile: [{ request_id: "two", message: "Leave Friday free", at, accepted: true, steers: true }],
    });
    localStorage.setItem(store, value);
    sessionStorage.setItem(store, value);
    renderAt(`/?chat=${sessionId}`);
    const panel = await chat();
    await settle(1500);
    expect(panel.getByText("Leave Friday free")).toBeInTheDocument();
    expect(hz.answered).toHaveLength(0);
  });

  it("S11 hold nothing up on another device either", async () => {
    const hz = server();
    hz.add({ id: "one", role: "user", text: "Sort my week" });
    hz.add({ id: "two", role: "user", text: "Leave Friday free" });
    hz.add({ id: "reply-one", role: "assistant", text: "Sor", ending: "stopped" } as never);
    renderAt(`/?chat=${sessionId}`);
    const panel = await chat();
    await settle(1500);
    expect(hz.answered).toHaveLength(0);
    expect(field()).toBeEnabled();
    expect(panel.getByText("Not read yet")).toBeInTheDocument();
    fireEvent.click(panel.getByRole("button", { name: "Send now" }));
    await waitFor(() => expect(hz.answered).toEqual(["two"]));
    await hz.end();
    expect(await panel.findByText("Answer 1")).toBeInTheDocument();
    expect(panel.queryByText("Not read yet")).toBeNull();
  });

  it("S12 come back into the field of another device", async () => {
    const hz = server();
    hz.add({ id: "one", role: "user", text: "Sort my week" });
    hz.add({ id: "two", role: "user", text: "Leave Friday free" });
    hz.add({ id: "reply-one", role: "assistant", text: "Sor", ending: "stopped" } as never);
    renderAt(`/?chat=${sessionId}`);
    const panel = await chat();
    fireEvent.click(await panel.findByRole("button", { name: "Take back" }));
    await waitFor(() => expect(field()).toHaveValue("Leave Friday free"));
    expect(hz.leaves).toEqual(["two"]);
    expect(hz.answered).toHaveLength(0);
  });
});
