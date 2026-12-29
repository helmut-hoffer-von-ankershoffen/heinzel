// Two windows, or a computer and a phone, on one chat: whoever writes while an answer runs elsewhere can send it as the
// first window can, and no message is called unanswered once the record has its answer.
import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { shell } from "@/test/fixtures";
import { ownComputer } from "@/test/ownComputer";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessionId = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";

beforeEach(ownComputer);
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

/** Another window of this browser says that something changed, so this one reads the record anew. */
function tellOthers() {
  const channel = new BroadcastChannel("hz.heinzel");
  channel.postMessage({ ids: null });
  setTimeout(() => channel.close(), 50);
}

type Row = { id: string; seq: number; role: string; text: string; at: string; turn_id?: string };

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
