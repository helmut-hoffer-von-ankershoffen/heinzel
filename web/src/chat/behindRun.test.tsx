// What is written while a run of the Heinzel's own is at work is no mistake: it stands there as sent, one line says what
// it waits for, and the answer comes when the run is over. Only a long run offers Stop, and that means the run.
import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { frame } from "@/test/chat";
import { shell } from "@/test/fixtures";
import { ownComputer } from "@/test/ownComputer";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessionId = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const run = "run-msg-1";
const at = new Date(Date.now() - 1000).toISOString();
const WAITS = "Bruno is finishing something, then answers you";
type Row = { id: string; seq: number; role: string; text: string; origin?: string; job_run?: object; ending?: string };

beforeEach(ownComputer);
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

/** `shown`: the page knows of the run, whose line the background service or a message had written. */
function server({ seconds = 2, shown = false, origin = "daemon" } = {}) {
  const sent: { request_id: string; when_busy: string }[] = [];
  const asked: string[] = [];
  const stops: string[] = [];
  const messages: Row[] = [];
  let works = true;
  let say: (event: string, data: object) => void = () => {};
  let close = () => {};
  const add = (row: Omit<Row, "seq">) => messages.push({ ...row, seq: messages.length + 1 });
  if (shown) add({ id: run, role: "user", text: "News from Lotte", origin, job_run: { run_id: run, title: "News" } });
  const read = (row: Row) => ({ at, status: "completed", ...row });
  const has = (id: string) => messages.some((each) => each.id === `reply-${id}`);
  const answer = (id: string, more = {}) => {
    add({ id: `reply-${id}`, role: "assistant", text: "Answered.", ...more });
    return read(messages.at(-1) as Row);
  };
  mockApi({
    ...shell,
    "/api/heinzel/session": () => ({
      session_id: sessionId,
      name: "Bruno",
      profile_revision: 1,
      messages: messages.map(read),
      queue_head: messages.filter((row) => row.role === "user" && !has(row.id)).map(read)[0] ?? null,
    }),
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.json();
      sent.push(body);
      add({ id: body.request_id, role: "user", text: body.message, origin: "web-session" });
      const place = { inbox_position: messages.length, disposition: "accepted" };
      return { session_id: sessionId, request_id: body.request_id, ...place };
    },
    "/api/heinzel/stop-chat-turn": async (request: Request) => {
      const { request_id } = await request.json();
      stops.push(request_id);
      return { session_id: sessionId, request_id, stopping: true, finishing: [] };
    },
    "/api/heinzel/chat-turn-state": (request: Request) => {
      const request_id = new URL(request.url).searchParams.get("request_id") ?? "";
      const own = request_id === run && works;
      return {
        ...{ session_id: sessionId, request_id, running: own, tools: 0 },
        status: has(request_id) ? "completed" : own ? "unresolved" : "pending",
        ...(works ? { seconds, ...(own ? { turn_id: "of-the-run" } : { waits_for: run }) } : {}),
      };
    },
    "/api/stream/heinzel/answer-chat": async (request: Request) => {
      const { request_id } = await request.json();
      asked.push(request_id);
      return new Response(
        new ReadableStream({
          start(controller) {
            say = (event, data) => controller.enqueue(new TextEncoder().encode(frame(event, data)));
            close = () => controller.close();
            if (works) say("waits", { request_id: run, seconds });
          },
        }),
        { headers: { "Content-Type": "text/event-stream" } },
      );
    },
  });
  return {
    ...{ sent, asked, stops },
    /** The run has its end, and the answer to the person begins. */
    runEnds: (refused = "") =>
      act(async () => {
        works = false;
        if (shown) answer(run, { job_run: { run_id: run, title: "News" } });
        say("waits", { request_id: null, seconds: 0 });
        if (!refused) return say("turn", { turn: "own" });
        say("error", { error: refused, status: 400 });
        close();
      }),
    answers: () =>
      act(async () => {
        const request_id = asked.at(-1) as string;
        say("result", { data: { session_id: sessionId, request_id, message: answer(request_id) } });
        close();
      }),
    /** hz ends while the message waits; it answers it by itself after its start. */
    restarts: () =>
      act(async () => {
        say("error", { error: "hz is about to restart", status: 400 });
        close();
      }),
    answersByItself: () => {
      works = false;
      answer(sent[0]?.request_id as string);
    },
  };
}

async function write(text: string) {
  const composer = await screen.findByLabelText(/^Message /);
  await waitFor(() => expect(composer).toBeEnabled());
  fireEvent.change(composer, { target: { value: text } });
  const send = screen.getByRole("button", { name: "Send" });
  await waitFor(() => expect(send).toBeEnabled());
  fireEvent.click(send);
}
const line = () => document.querySelector("[data-working-line] [data-doing]")?.textContent;
/** What stands under a message that got no answer. */
const wrong = () => document.querySelector('[data-message-state^="not-"]')?.textContent ?? null;
const stop = () => screen.queryByRole("button", { name: "Stop" });

describe("a message written into a run", () => {
  it("stands there as sent, says what it waits for and gets its answer", async () => {
    const hz = server();
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    await waitFor(() => expect(line()).toBe(WAITS));
    expect(wrong()).toBeNull();
    expect(stop()).toBeNull();
    await expectAccessible(document.querySelector("[data-chat]") as HTMLElement);
    await hz.runEnds();
    await waitFor(() => expect(line()).toBe("Thinking"));
    expect(stop()).not.toBeNull();
    await hz.answers();
    expect(await screen.findByText("Answered.")).toBeInTheDocument();
    expect(hz.asked).toEqual([hz.sent[0]?.request_id]);
  });

  it("offers Stop for a run that takes long, and what was written goes on after it", async () => {
    const hz = server({ seconds: 11 });
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    await waitFor(() => expect(line()).toBe(WAITS));
    await waitFor(() => expect(stop()).not.toBeNull());
    fireEvent.click(stop() as HTMLElement);
    await waitFor(() => expect(hz.stops).toEqual([run]));
    await hz.runEnds();
    await waitFor(() => expect(line()).toBe("Thinking"));
    await hz.answers();
    expect(await screen.findByText("Answered.")).toBeInTheDocument();
    expect(document.querySelector('[data-message-state="held"]')).toBeNull();
  });

  it.each(["daemon", "web-session"])("can be written while the page shows the run (%s)", async (origin) => {
    const hz = server({ shown: true, origin });
    renderAt(`/?chat=${sessionId}`);
    await screen.findByText(/News from Lotte|News/);
    await write("Sort my week");
    await waitFor(() => expect(line()).toBe(WAITS));
    expect(hz.sent[0]?.when_busy).toBe("follow_up");
    await hz.runEnds();
    await hz.answers();
    expect((await screen.findAllByText("Answered.")).length).toBeGreaterThan(0);
  });

  it("is no failure when hz restarts meanwhile", async () => {
    const hz = server();
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    await waitFor(() => expect(line()).toBe(WAITS));
    await hz.restarts();
    await waitFor(() => expect(line()).toBe(WAITS));
    expect(wrong()).toBeNull();
    hz.answersByItself();
    expect(await screen.findByText("Answered.", {}, { timeout: 5000 })).toBeInTheDocument();
  });

  it("says why when its answer fails right after the run", async () => {
    const hz = server();
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    await waitFor(() => expect(line()).toBe(WAITS));
    await hz.runEnds("Your AI is signed out.");
    await waitFor(() => expect(wrong()).toContain("Your AI is signed out"));
  });

  it("says after a reload what it waits for", async () => {
    const hz = server();
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    await waitFor(() => expect(line()).toBe(WAITS));
    cleanup();
    renderAt(`/?chat=${sessionId}`);
    await waitFor(() => expect(line()).toBe(WAITS));
    expect(wrong()).toBeNull();
    hz.answersByItself();
    expect(await screen.findByText("Answered.", {}, { timeout: 5000 })).toBeInTheDocument();
  });
});
