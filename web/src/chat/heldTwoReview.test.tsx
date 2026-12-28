// Words nobody had read at a Stop, over a reload and on another device (ADR 0157): the tests of a reviewer. Made up.
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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
  const runs: string[] = [];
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
      const status = leaves.includes(request_id)
        ? "abandoned"
        : over
          ? "completed"
          : runs.includes(request_id)
            ? "unresolved"
            : "pending";
      return { session_id: sessionId, request_id, status, running: runs.includes(request_id), tools: 0 };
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
    runs,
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
const field = () => screen.getByLabelText(/^Message /) as HTMLTextAreaElement;
const settle = (ms = 700) => act(async () => new Promise((done) => setTimeout(done, ms)));

const mine = (meanwhile: object[], extra: object = {}) => {
  const value = JSON.stringify({
    version: 1,
    session_id: sessionId,
    saved_at: Date.now(),
    text: "",
    pending: null,
    agentPending: null,
    checkInRequest: null,
    meanwhile,
    ...extra,
  });
  localStorage.setItem(`hz.durable.composer.${sessionId}`, value);
  sessionStorage.setItem(`hz.durable.composer.${sessionId}`, value);
};
const two = { request_id: "two", message: "Leave Friday free", at, accepted: true, steers: true };
const stoppedTalk = (hz: ReturnType<typeof server>, more: string[] = []) => {
  hz.add({ id: "one", role: "user", text: "Sort my week" });
  hz.add({ id: "two", role: "user", text: "Leave Friday free" });
  for (const id of more) hz.add({ id, role: "user", text: `More ${id}` });
  hz.add({ id: "reply-one", role: "assistant", text: "Sor", ending: "stopped" } as never);
};
const opened = async () => {
  renderAt(`/?chat=${sessionId}`);
  const panel = await chat();
  await settle(1200);
  return panel;
};

describe("review: words since a Stop on two devices", () => {
  it("T1 are not called unread here once the phone has sent them on and they have their answer", async () => {
    const hz = server();
    stoppedTalk(hz);
    hz.add({ id: "reply-two", role: "assistant", text: "Friday is free" });
    mine([{ ...two, held: true }]);
    const panel = await opened();
    expect(panel.getByText("Friday is free")).toBeInTheDocument();
    expect(panel.queryByText("Not read yet")).toBeNull();
    expect(panel.queryByRole("button", { name: "Take back" })).toBeNull();
    expect(hz.answered).toHaveLength(0);
  });

  it("T2 are not called unread while another device has them answered", async () => {
    const hz = server();
    stoppedTalk(hz);
    hz.runs.push("two");
    const panel = await opened();
    expect(panel.queryByText("Not read yet")).toBeNull();
    expect(panel.getByRole("button", { name: "Stop" })).toBeInTheDocument();
  });

  it("T3 go out in their order from another device, each once", async () => {
    const hz = server();
    stoppedTalk(hz, ["three"]);
    const panel = await opened();
    expect(panel.getAllByRole("button", { name: "Send now" })).toHaveLength(1);
    fireEvent.click(panel.getByRole("button", { name: "Send now" }));
    await waitFor(() => expect(hz.answered).toEqual(["two"]));
    await hz.end();
    await waitFor(() => expect(hz.answered).toEqual(["two", "three"]));
    await hz.end();
    await settle();
    expect(hz.answered).toEqual(["two", "three"]);
    expect(panel.queryByText("Not read yet")).toBeNull();
  });

  it("T4 a second Stop holds the rest again", async () => {
    const hz = server();
    stoppedTalk(hz, ["three"]);
    const panel = await opened();
    fireEvent.click(panel.getByRole("button", { name: "Send now" }));
    await waitFor(() => expect(hz.answered).toEqual(["two"]));
    fireEvent.click(await panel.findByRole("button", { name: "Stop" }));
    await hz.end("stopped");
    await settle();
    expect(hz.answered).toEqual(["two"]);
    expect(panel.getAllByText("Not read yet")).toHaveLength(1);
    expect(field()).toBeEnabled();
  });

  it("T5 hold nothing up on another device after a job has reported in the chat", async () => {
    const hz = server();
    stoppedTalk(hz);
    hz.add({ id: "report", role: "assistant", text: "The letters are sorted.", job_run: "run-1" } as never);
    await opened();
    expect(hz.answered).toHaveLength(0);
    expect(field()).toBeEnabled();
  });

  it("T6 are taken along by what is written on another device", async () => {
    const hz = server();
    stoppedTalk(hz);
    await opened();
    await write("And Monday too");
    await waitFor(() => expect(hz.answered).toEqual(["two"]));
    await waitFor(() => expect(hz.sent.map((each) => each.message)).toEqual(["And Monday too"]));
    await hz.end();
    await settle();
    expect(new Set(hz.answered).size).toBe(hz.answered.length);
    expect(field()).toHaveValue("");
  });
});
