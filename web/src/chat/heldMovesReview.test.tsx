// Words nobody had read at a Stop, over a reload and on another device (ADR 0157): the tests of a reviewer. Made up.
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { frame } from "@/test/chat";
import { shell } from "@/test/fixtures";
import { ownComputer } from "@/test/ownComputer";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessionId = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = new Date().toISOString(); // a talk of this minute, so the page looks again by itself
type Row = { id: string; seq: number; role: string; text: string; took_in?: string; heard_in?: string };

beforeEach(ownComputer);
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  broken.now = false;
  stopBrings.now = false;
  vi.unstubAllGlobals();
});

const broken = { now: false };
const stopBrings = { now: false };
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
    "/api/heinzel/session": () =>
      broken.now
        ? { status: 503, body: { error: "busy" } }
        : {
            session_id: sessionId,
            name: "Bruno",
            profile_revision: 1,
            messages: messages.map((row) => ({ at, status: "completed", ...row })),
            queue_head:
              messages
                .filter((row) => row.role === "user" && !leaves.includes(row.id))
                .filter((row) => !messages.some((each) => each.id === `reply-${row.id}` || each.took_in === row.id))
                .map((row) => ({ at, status: "completed", ...row }))[0] ?? null,
          },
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
    "/api/heinzel/stop-chat-turn": () => {
      if (!stopBrings.now) return { session_id: sessionId, finishing: [] };
      const row = { id: `reply-${answered[0]}`, role: "assistant", text: "Answer 1", ending: "stopped" };
      add(row as never);
      return {
        session_id: sessionId,
        finishing: [],
        answer: { at, status: "completed", ...row, seq: messages.length },
      };
    },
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

/** Asks for something, and says two more things as soon as the answer has begun. */
async function sayMore(hz: ReturnType<typeof server>, ...more: string[]) {
  renderAt(`/?chat=${sessionId}`);
  await write("Sort my week");
  const panel = await chat();
  await panel.findByRole("button", { name: "Stop" });
  await waitFor(() => expect(hz.answered).toHaveLength(1));
  for (const [n, words] of more.entries()) {
    await write(words);
    await waitFor(() => expect(hz.sent).toHaveLength(n + 2));
  }
  return panel;
}

describe("review: words since a Stop, while things move", () => {
  it("V1 stay held when the record can't be read right after the Stop", async () => {
    const hz = server();
    const panel = await sayMore(hz, "Leave Friday free", "And Monday");
    fireEvent.click(panel.getByRole("button", { name: "Stop" }));
    await settle(50);
    broken.now = true;
    await hz.end("stopped");
    await settle(900);
    expect(hz.answered).toHaveLength(1);
    expect(panel.getAllByText("Not read yet")).toHaveLength(2);
    broken.now = false;
    await settle(2500);
    expect(hz.answered).toHaveLength(1);
    expect(panel.getAllByText("Not read yet")).toHaveLength(2);
  });

  it("V6 are held again as soon as the record can be read", async () => {
    const hz = server();
    const panel = await sayMore(hz, "Leave Friday free", "And Monday");
    fireEvent.click(panel.getByRole("button", { name: "Stop" }));
    await settle(50);
    broken.now = true;
    await hz.end("stopped");
    await settle(900);
    expect(hz.answered).toHaveLength(1);
    broken.now = false;
    act(() => void window.dispatchEvent(new Event("visibilitychange")));
    await settle(4000);
    expect(hz.answered).toHaveLength(1);
    expect(panel.getAllByText("Not read yet")).toHaveLength(2);
  }, 15_000);

  it("V7 stay held when the Stop itself brings the end, and the record can't be read", async () => {
    const hz = server();
    const panel = await sayMore(hz, "Leave Friday free", "And Monday");
    stopBrings.now = true;
    broken.now = true;
    fireEvent.click(panel.getByRole("button", { name: "Stop" }));
    await settle(900);
    expect(hz.answered).toHaveLength(1);
    expect(panel.getAllByText("Not read yet")).toHaveLength(2);
  });

  it("V2 follow the phone: held, being answered there, answered", async () => {
    const hz = server();
    stoppedTalk(hz);
    mine([{ ...two, held: true }]);
    const panel = await opened();
    expect(panel.getByText("Not read yet")).toBeInTheDocument();
    hz.runs.push("two");
    await settle(2600);
    expect(panel.queryByText("Not read yet")).toBeNull();
    expect(panel.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    hz.runs.pop();
    hz.add({ id: "reply-two", role: "assistant", text: "Friday is free" });
    await settle(2600);
    expect(panel.getByText("Friday is free")).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Stop" })).toBeNull();
    expect(panel.queryByText("Not read yet")).toBeNull();
    expect(field()).toBeEnabled();
    expect(hz.answered).toHaveLength(0);
  }, 15_000);

  it("V3 the second of two is never sent from here while the phone answers the first", async () => {
    const hz = server();
    stoppedTalk(hz, ["three"]);
    mine([
      { ...two, held: true },
      { ...two, request_id: "three", message: "More three", held: true },
    ]);
    const panel = await opened();
    hz.runs.push("two");
    await settle(2600);
    hz.runs.pop();
    hz.add({ id: "reply-two", role: "assistant", text: "Friday is free" });
    await settle(2600);
    expect(hz.answered).toHaveLength(0);
    hz.runs.push("three");
    await settle(2600);
    hz.runs.pop();
    hz.add({ id: "reply-three", role: "assistant", text: "Done too" });
    await settle(2600);
    expect(panel.getByText("Done too")).toBeInTheDocument();
    expect(panel.queryByText("Not read yet")).toBeNull();
    expect(field()).toBeEnabled();
    expect(hz.answered).toHaveLength(0);
  }, 20_000);

  it("V4 a Stop on the phone of what it had sent on holds the rest here again", async () => {
    const hz = server();
    stoppedTalk(hz, ["three"]);
    mine([
      { ...two, held: true },
      { ...two, request_id: "three", message: "More three", held: true },
    ]);
    const panel = await opened();
    hz.add({ id: "reply-two", role: "assistant", text: "Fri", ending: "stopped" } as never);
    await settle(2600);
    expect(panel.getAllByText("Not read yet")).toHaveLength(1);
    fireEvent.click(panel.getByRole("button", { name: "Send now" }));
    await waitFor(() => expect(hz.answered).toEqual(["three"]));
  }, 15_000);

  it("V5 taken back on the phone they are gone here, and the field is free", async () => {
    const hz = server();
    stoppedTalk(hz);
    mine([{ ...two, held: true }]);
    const panel = await opened();
    hz.leaves.push("two");
    await settle(2600);
    expect(panel.queryByRole("button", { name: "Send now" })).toBeNull();
    expect(field()).toBeEnabled();
    expect(hz.answered).toHaveLength(0);
  }, 15_000);
});
