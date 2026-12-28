// One line says what a running answer does, which step that is and for how long; the steps fold under it, and later
// under the answer. Never two states at once: "Sending…" ends when hz has the message.

import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { base } from "@/test/chat";
import { dataRights } from "@/test/dataRights";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { clock, type Work, WorkingLine, workAfter } from "./WorkingLine";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const turn = `interactive-${"a".repeat(64)}`;
const at = "2026-11-14T09:00:00Z";
const step = (number: number, status = "completed", title = "Read a letter") => ({
  step: number,
  title,
  status,
  at,
  seconds: status === "running" ? null : 6,
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  sessionStorage.clear();
  localStorage.clear();
});

const chat = async () => within(await screen.findByRole("complementary", { name: "Chat" }));
const line = () => document.querySelector("[data-working-line]") as HTMLElement | null;

/** A conversation whose newest message is being answered: by this window's stream, or by somebody else. */
function server({
  elsewhere = false,
  sentAt = at,
  steps = () => ({ session_id: helmi, turn_id: turn, items: [step(1), step(2, "proposed")] }) as unknown,
} = {}) {
  const question = { id: "cli-1", seq: 1, role: "user", origin: "cli", text: "Read my letters", at: sentAt };
  const reply = {
    id: "r",
    seq: 9,
    role: "assistant",
    text: "All are read.",
    at,
    turn_id: turn,
    steps: 2,
    seconds: 100,
  };
  const state = {
    status: "unresolved",
    running: true,
    turn_id: turn as string | null,
    seconds: 100 as number | null,
    step: 12,
    doing: "Read a letter",
  };
  let messages: Record<string, unknown>[] = elsewhere ? [question] : [];
  let push: ((event: string, data: unknown) => void) | null = null;
  let accept = () => {};
  const accepted = new Promise<void>((resolve) => {
    accept = resolve;
  });
  const { calls } = mockApi({
    ...base,
    "/api/system/runner/chat/heinzel-actions": () => [],
    ...dataRights(helmi),
    "/api/heinzel/sessions": {
      sessions: [{ session_id: helmi, name: "Helmi", state: "awake", last_seq: 1, updated_at: at }],
    },
    "/api/heinzel/tool-activity": {
      session_id: helmi,
      items: [{ seq: 4, at, turn_id: turn, tool: "hz:letters-read", status: "completed" }],
    },
    "/api/heinzel/session": () => ({
      session_id: helmi,
      heinzel_id: helmi,
      name: "Helmi",
      messages,
      queue_head: elsewhere && state.status !== "completed" ? { ...question, status: "pending" } : null,
    }),
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.clone().json();
      await accepted;
      return { session_id: helmi, request_id: body.request_id, disposition: "started", inbox_position: 1 };
    },
    "/api/stream/heinzel/answer-chat": async (request: Request) => {
      const { request_id } = await request.clone().json();
      const encoder = new TextEncoder();
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          push = (event, data) => {
            if (event === "result") {
              messages = [{ id: request_id, seq: 1, role: "user", text: "Read my letters", at }, reply];
              data = { data: { session_id: helmi, request_id, message: reply } };
            }
            controller.enqueue(encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`));
            if (event === "result") controller.close();
          };
        },
      });
      return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
    },
    "/api/heinzel/chat-turn-state": (request: Request) => ({
      session_id: helmi,
      request_id: new URL(request.url).searchParams.get("request_id"),
      ...state,
    }),
    "/api/heinzel/chat-turn-steps": () => steps(),
  });
  return {
    calls,
    accept: () => accept(),
    tell: async (event: string, data: unknown = null) => {
      await waitFor(() => expect(push).not.toBeNull());
      await act(async () => push?.(event, data));
    },
    finish: () => {
      Object.assign(state, { status: "completed", running: false, turn_id: null, seconds: null, step: 0, doing: "" });
      messages = [question, reply];
    },
  };
}

describe("the line of what it does", () => {
  it("follows the answer from Sending to the last word, one state at a time, and folds its steps", async () => {
    const { accept, tell } = server();
    renderAt(`/doctor?chat=${helmi}`);
    const user = userEvent.setup();
    const panel = await chat();
    await user.type(await panel.findByLabelText("Message Helmi"), "Read my letters");
    await user.click(panel.getByRole("button", { name: "Send" }));
    // With the press already, and once: the line says that it is being sent.
    expect(await panel.findByText("Sending…")).toBeInTheDocument();
    expect(line()).toHaveTextContent(/^.*Sending… · 0:0\d$/);
    expect(panel.getByRole("button", { name: "Stop" })).toBeEnabled(); // from the press on
    accept();
    expect(await panel.findByText("Thinking")).toBeInTheDocument();
    expect(panel.queryByText("Sending…")).toBeNull();
    expect(panel.getByRole("button", { name: "Stop" })).toBeEnabled();
    // Nothing draws the eye away while it works.
    expect(panel.queryByText(/tool activity|check-in/i)).toBeNull();
    await tell("step", { turn, step: 1, title: "Read a letter", writes: false });
    expect(line()).toHaveTextContent(/Read a letter · step 1 · 0:0\d$/);
    await expectAccessible(document.body);
    await user.click(within(line() as HTMLElement).getByText("Read a letter"));
    const list = await panel.findByRole("region", { name: "Steps of this answer" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    await tell("text", { text: "All" });
    expect(line()).toHaveTextContent(/Writing the answer · step 1/);
    await tell("result");
    // The saved answer takes the place of the one that was being written: what stands there then counts.
    await waitFor(() => expect(panel.getByText("All are read.")).toBeInTheDocument());
    await waitFor(() => expect(line()).toBeNull());
    // The steps stay with the answer, in plain words; the exact record is one more click away.
    expect(panel.queryByText(/Tool activity for this reply/)).toBeNull();
    await user.click(panel.getByText("About this answer"));
    expect(panel.getByText("2 steps")).toBeVisible();
    expect(panel.getByText("1:40")).toBeVisible();
    const taken = await panel.findByRole("region", { name: "Steps of this answer" });
    expect(within(taken).getByText("waits for your approval")).toBeInTheDocument();
    expect(panel.getByText("Tool activity for this reply · 1 events")).toBeInTheDocument();
    await expectAccessible(document.body);
  });

  it.each([
    ["steps", { session_id: helmi, turn_id: turn, items: [step(1), step(2)] }],
    ["a failure", new Response("{}", { status: 500 })],
  ])("shows the exact record together with %s, so that nothing moves under a press", async (_, answer) => {
    let answered = (_: unknown) => {};
    const held = new Promise<unknown>((resolve) => {
      answered = resolve;
    });
    server({ elsewhere: true, steps: () => held }).finish();
    renderAt(`/doctor?chat=${helmi}`);
    const panel = await chat();
    await userEvent.setup().click(await panel.findByText("About this answer"));
    expect(await panel.findByRole("region", { name: "Steps of this answer" })).toBeInTheDocument();
    await act(async () => void (await new Promise((resolve) => setTimeout(resolve, 50))));
    expect(panel.queryByText(/Tool activity for this reply/)).toBeNull();
    answered(answer);
    expect(await panel.findByText("Tool activity for this reply · 1 events")).toBeInTheDocument();
  });

  it("does not take the second click of a double-click on Send for a Stop", async () => {
    const { accept, calls } = server();
    renderAt(`/doctor?chat=${helmi}`);
    const user = userEvent.setup();
    const panel = await chat();
    await user.type(await panel.findByLabelText("Message Helmi"), "Read my letters");
    accept();
    await user.click(panel.getByRole("button", { name: "Send" }));
    const stop = await panel.findByRole("button", { name: "Stop" });
    act(() => void stop.dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 2 })));
    expect(stop).toBeEnabled();
    expect(calls.filter((call) => call.url.includes("stop-chat-turn"))).toHaveLength(0);
  });

  it("tells the same of an answer another window waits for, however long ago it was asked", async () => {
    const { finish } = server({ elsewhere: true, sentAt: new Date(Date.now() - 9 * 60_000).toISOString() });
    renderAt(`/doctor?chat=${helmi}`);
    const panel = await chat();
    await waitFor(() => expect(line()).toHaveTextContent(/Read a letter · step 12 · 1:4\d$/));
    expect(panel.queryByText("Still answering…")).toBeNull();
    expect(panel.getByRole("button", { name: "Stop" })).toBeEnabled();
    finish();
    expect(await panel.findByText("All are read.", {}, { timeout: 5000 })).toBeInTheDocument();
    await waitFor(() => expect(line()).toBeNull());
  });
});

describe("its picture", () => {
  const work: Work = { requestId: "a", turn: null, step: 0, title: "", began: Date.now() };
  const shows = () => document.querySelector("[data-picture]")?.getAttribute("data-picture");
  const said = () => document.querySelector("[data-doing]")?.textContent;
  const draw = (now: Work, stopping = false) => (
    <WorkingLine sessionId={helmi} name="Helmi" work={now} stopping={stopping} />
  );
  const heard = (now: Work, event: string, data: Record<string, unknown>) => workAfter(now, { event, data }) ?? now;

  it("belongs to the step that really runs, and never says something else than the words beside it", () => {
    vi.useFakeTimers();
    mockApi({ ...base });
    const view = render(draw({ ...work, title: "Sending…" }));
    expect(shows()).toBe("goes");
    view.rerender(draw(work));
    expect([shows(), said()]).toEqual(["think", "Thinking"]);
    let now = heard(heard(work, "doing", { kind: "search" }), "step", { step: 1, title: "Search the web" });
    view.rerender(draw(now));
    expect([shows(), said()]).toEqual(["search", "Search the web"]);
    // Back at once: the step is still seen for a moment, then the model thinks.
    now = heard(now, "doing", { kind: "think" });
    view.rerender(draw(now));
    expect([shows(), said()]).toEqual(["search", "Search the web"]);
    act(() => void vi.advanceTimersByTime(700));
    expect([shows(), said()]).toEqual(["think", "Thinking"]);
    now = heard(now, "text", { text: "It" });
    view.rerender(draw(now));
    expect([shows(), said()]).toEqual(["write", "Writing the answer"]);
    view.rerender(draw(now, true));
    expect([shows(), said()]).toEqual(["wait", "Stopping…"]);
  });

  it("works, when hz does not say what kind of step it is, or says one this page does not know", () => {
    mockApi({ ...base });
    const now = heard(work, "step", { step: 1, title: "Read a letter" });
    const view = render(draw(now));
    expect(shows()).toBe("work");
    view.rerender(draw(heard(now, "doing", { kind: "sings" })));
    expect(shows()).toBe("work");
  });
});

describe("its clock and its words", () => {
  const work: Work = { requestId: "a", turn: null, step: 0, title: "", began: 1_000_000 };

  it("counts on by itself and never runs back when hz rounds its seconds", () => {
    vi.useFakeTimers({ now: 1_100_000 });
    mockApi({ ...base });
    const view = render(<WorkingLine sessionId={helmi} name="Helmi" work={work} stopping={false} />);
    const time = () => document.querySelector("[data-elapsed]")?.textContent;
    expect(time()).toBe(" · 1:40");
    act(() => void vi.advanceTimersByTime(3000));
    expect(time()).toBe(" · 1:43");
    view.rerender(<WorkingLine sessionId={helmi} name="Helmi" work={{ ...work, began: 1_000_900 }} stopping={false} />);
    expect(time()).toBe(" · 1:43");
    view.rerender(<WorkingLine sessionId={helmi} name="Helmi" work={{ ...work, began: 1_000_900 }} stopping />);
    expect(screen.getByText("Stopping…")).toBeInTheDocument();
    view.rerender(
      <WorkingLine
        sessionId={helmi}
        name="Helmi"
        work={{ ...work, requestId: "b", began: 1_103_000 }}
        stopping={false}
      />,
    );
    expect(time()).toBe(" · 0:00"); // the next answer starts anew
  });

  it("shows minutes and hours", () => {
    expect([0, 59.9, 100, 725, 3723, -4].map(clock)).toEqual(["0:00", "0:59", "1:40", "12:05", "1:02:03", "0:00"]);
  });

  it("ignores an event it cannot read, as from a newer hz", () => {
    expect(workAfter(work, { event: "step", data: { step: "three" } })).toBeNull();
    expect(workAfter(work, { event: "task", data: { text: "x" } })).toBeNull();
    expect(workAfter(work, { event: "turn", data: { turn } })).toEqual({ ...work, turn });
    expect(workAfter(work, { event: "turn", data: {} })).toBeNull();
    expect(workAfter(work, { event: "step", data: { step: 3, title: "Read" } })).toMatchObject({ turn: null, step: 3 });
  });
});
