// One line says for how long a Heinzel works on an answer, what goes on now and how much runs beside it; what it said and
// did stands above, and stays with the answer. Never two states at once: "Sending…" ends when hz has the message.

import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { base } from "@/test/chat";
import { dataRights } from "@/test/dataRights";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { clock, type Work, WorkingLine, workAfter } from "./WorkingLine";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const turn = `interactive-${"a".repeat(64)}`;
const at = "2026-11-14T09:00:00Z";
const reads = { kind: "tool", title: "Read a letter", where: "" };
const did = (count: number, now: object | null = null) => ({
  language: "English",
  pieces: [{ said: "", steps: [{ kind: "tool", count }], failed: 0, running: now ? 1 : 0, first: 4, last: 4 + count }],
  now,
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
function server({ elsewhere = false, sentAt = at } = {}) {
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
    did: did(2),
  };
  const state = {
    status: "unresolved",
    running: true,
    turn_id: turn as string | null,
    seconds: 100 as number | null,
    step: 12,
    doing: "Read a letter",
    did: did(12, reads) as object | null,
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
    "/api/heinzel/commands": { able: true, running: [], ended: [] },
  });
  return {
    calls,
    accept: () => accept(),
    tell: async (event: string, data: unknown = null) => {
      await waitFor(() => expect(push).not.toBeNull());
      await act(async () => push?.(event, data));
    },
    state,
    finish: () => {
      Object.assign(state, {
        did: null,
        status: "completed",
        running: false,
        turn_id: null,
        seconds: null,
        step: 0,
        doing: "",
      });
      messages = [question, reply];
    },
  };
}

describe("the line of what it does", () => {
  it("follows the answer from Sending to the last word, one state at a time, and leaves its steps there", async () => {
    const { accept, tell, state } = server();
    Object.assign(state, { did: did(1, reads) });
    renderAt(`/doctor?chat=${helmi}`);
    const user = userEvent.setup();
    const panel = await chat();
    await user.type(await panel.findByLabelText("Message Helmi"), "Read my letters");
    await user.click(panel.getByRole("button", { name: "Send" }));
    // With the press already, and once: the line says that it is being sent.
    expect(await panel.findByText("Sending…")).toBeInTheDocument();
    expect(line()).toHaveTextContent(/0:0\d · Sending…$/);
    expect(panel.getByRole("button", { name: "Stop" })).toBeEnabled(); // from the press on
    accept();
    expect(await panel.findByText("thinks …")).toBeInTheDocument();
    expect(panel.queryByText("Sending…")).toBeNull();
    expect(panel.getByRole("button", { name: "Stop" })).toBeEnabled();
    // Nothing draws the eye away while it works.
    expect(panel.queryByText(/tool activity|check-in/i)).toBeNull();
    await tell("step", { turn, step: 1, title: "Read a letter", writes: false });
    await waitFor(() => expect(line()).toHaveTextContent(/0:0\d · Read a letter$/));
    expect(panel.getByRole("button", { name: "1 tool used, 1 step still running" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    await expectAccessible(document.body);
    // The step is over with the word of the stream, before hz is asked again.
    await tell("step", { turn, step: 1, title: "", writes: false });
    expect(line()).toHaveTextContent(/0:0\d · thinks …$/);
    await tell("text", { text: "All" });
    expect(line()).toHaveTextContent(/0:0\d · writes the answer$/);
    await tell("result");
    // The saved answer takes the place of the one that was being written: what stands there then counts.
    await waitFor(() => expect(panel.getByText("All are read.")).toBeInTheDocument());
    await waitFor(() => expect(line()).toBeNull());
    expect(panel.getByRole("button", { name: "2 tools used" })).toBeInTheDocument();
    // The exact record is one more click away.
    expect(panel.queryByText(/Tool activity for this reply/)).toBeNull();
    await user.click(panel.getByText("About this answer"));
    expect(panel.getByText("2 steps")).toBeVisible();
    expect(panel.getByText("1:40")).toBeVisible();
    // They stand above its words, step by step, and not once more here.
    expect(panel.queryByRole("region", { name: "Steps of this answer" })).toBeNull();
    expect(panel.getByText("Tool activity for this reply · 1 events")).toBeInTheDocument();
    await expectAccessible(document.body);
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
    await waitFor(() => expect(line()).toHaveTextContent(/1:4\d · Read a letter$/));
    expect(panel.getByRole("button", { name: "12 tools used, 1 step still running" })).toBeInTheDocument();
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
  const steps = (kind: string, title = "Search the web") => ({
    did: { language: "English", pieces: [], now: { kind, title, where: "" } } as unknown as Work["did"],
    asked: Date.now() + 1000,
  });
  const show = () => {
    const client = queryClient();
    const draw = (now: Work, stopping = false) => (
      <Providers client={client}>
        <WorkingLine sessionId={helmi} name="Helmi" work={now} stopping={stopping} />
      </Providers>
    );
    const view = render(draw({ ...work, title: "Sending…" }));
    return (now: Work, stopping = false) => view.rerender(draw(now, stopping));
  };
  const heard = (now: Work, event: string, data: Record<string, unknown>) => workAfter(now, { event, data }) ?? now;

  it("belongs to the step that really runs, and never says something else than the words beside it", () => {
    mockApi({ ...base });
    const draw = show();
    expect([shows(), said()]).toEqual(["goes", "Sending…"]);
    draw({ ...work, turn });
    expect([shows(), said()]).toEqual(["think", "thinks …"]);
    let now = heard(heard(work, "doing", { turn, kind: "search" }), "step", { turn, step: 1, title: "Search the web" });
    now = { ...now, ...steps("search") };
    draw(now);
    expect([shows(), said()]).toEqual(["search", "searches the web"]);
    // Back: what was read of it before may still name it, and neither the words nor the picture do.
    now = { ...heard(heard(now, "doing", { turn, kind: "think" }), "step", { turn, step: 1, title: "" }), asked: 0 };
    draw(now);
    expect([shows(), said()]).toEqual(["think", "thinks …"]);
    now = heard(now, "text", { text: "It" });
    draw(now);
    expect([shows(), said()]).toEqual(["write", "writes the answer"]);
    draw(now, true);
    expect([shows(), said()]).toEqual(["wait", "Stopping…"]);
  });

  it("shows of a tool what hz says of it, and works when hz says nothing, or what this page does not know", () => {
    mockApi({ ...base });
    const draw = show();
    const now = {
      ...heard(work, "step", { turn, step: 1, title: "Read a letter" }),
      ...steps("tool", "Read a letter"),
    };
    draw(now);
    expect([shows(), said()]).toEqual(["work", "Read a letter"]);
    draw(heard(now, "doing", { kind: "read" }));
    expect(shows()).toBe("read");
    draw(heard(now, "doing", { kind: "sings" }));
    expect(shows()).toBe("work");
  });
});

describe("its clock and its words", () => {
  const work: Work = { requestId: "a", turn: null, step: 0, title: "", began: 1_000_000 };

  it("counts on by itself and never runs back when hz rounds its seconds", () => {
    vi.useFakeTimers({ now: 1_100_000 });
    mockApi({ ...base });
    const client = queryClient();
    const view = render(<WorkingLine sessionId={helmi} name="Helmi" work={work} stopping={false} />, {
      wrapper: ({ children }) => <Providers client={client}>{children}</Providers>,
    });
    const time = () => document.querySelector("[data-elapsed]")?.textContent;
    expect(time()).toBe("1:40 · ");
    act(() => void vi.advanceTimersByTime(3000));
    expect(time()).toBe("1:43 · ");
    view.rerender(<WorkingLine sessionId={helmi} name="Helmi" work={{ ...work, began: 1_000_900 }} stopping={false} />);
    expect(time()).toBe("1:43 · ");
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
    expect(time()).toBe("0:00 · "); // the next answer starts anew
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
