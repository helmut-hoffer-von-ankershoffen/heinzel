// Words sent while an answer is on its way (ADR 0157): they stand in the conversation at once, say when the Heinzel
// reads them and that it did, and get an answer of their own when there was no further step.
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setFirst } from "@/chat/add/things";
import { DRAFT_PREFIX } from "@/lib/keptDrafts";
import { frame } from "@/test/chat";
import { shell } from "@/test/fixtures";
import { ownComputer } from "@/test/ownComputer";
import { expectAccessible, mockApi } from "@/test/render";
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

/** `first`: hz takes the first message only then. `refuses`: hz does not take what is sent in between. `drops`: it does, and its word about that gets lost once. */
function server({ refuses = false, drops = false } = {}, first?: Promise<void>) {
  const sent: { request_id: string; message: string; when_busy: string }[] = [];
  const answered: string[] = [];
  const leaves: string[] = [];
  const messages: Row[] = [];
  let say: (event: string, data: object) => void = () => {};
  let end: (more?: object) => void = () => {};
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
      if (body.when_busy === "follow_up") await first;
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
      const status = leaves.includes(request_id) ? "abandoned" : "pending";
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
            end = (more = {}) => {
              const row = { id: `reply-${request_id}`, role: "assistant", text: `Answer ${answered.length}`, ...more };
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
    end: (more?: object) => act(async () => end(more)),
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

describe("words sent while an answer is on its way", () => {
  it("stand there at once, and say that they were read as soon as the Heinzel read them", async () => {
    const hz = server();
    const panel = await sayMore(hz);
    expect(await panel.findByText("Will be read at the next step")).toBeInTheDocument();
    await waitFor(() => expect(panel.getByText("Leave Friday free")).toBeInTheDocument());
    expect(screen.getByLabelText(/^Message /)).toHaveValue("");
    expect(panel.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    expect(hz.sent.map((each) => each.when_busy)).toEqual(["follow_up", "steer"]);
    const id = hz.sent[1]?.request_id ?? "";
    hz.add({ id: "short", role: "assistant", text: "Read while I worked.", took_in: id, heard_in: "own" });
    await hz.say("heard", { turn: "own", request_id: id });
    expect(await panel.findByText("Read while it worked")).toBeInTheDocument();
    await hz.end();
    expect(await panel.findByText("Answer 1")).toBeInTheDocument();
    // hz's short answer is that line, not a second answer; and nothing is asked again.
    expect(panel.queryByText("Read while I worked.")).toBeNull();
    expect(panel.getByText("Read while it worked")).toBeInTheDocument();
    expect(hz.answered).toHaveLength(1);
    await expectAccessible(document.body);
  });

  it("are the next message when the answer had no further step", async () => {
    const hz = server();
    const panel = await sayMore(hz);
    await panel.findByText("Will be read at the next step");
    await hz.end();
    expect(await panel.findByText("Answer 1")).toBeInTheDocument();
    await waitFor(() => expect(hz.answered).toEqual(hz.sent.map((each) => each.request_id)));
    expect(panel.queryByText("Will be read at the next step")).toBeNull();
    await hz.end();
    expect(await panel.findByText("Answer 2")).toBeInTheDocument();
    expect(hz.sent).toHaveLength(2);
    expect(panel.getAllByText("Leave Friday free")).toHaveLength(1);
  });

  /** Stop is pressed before anybody has read the words. */
  async function stopped(hz: ReturnType<typeof server>, how: "button" | "escape" | "elsewhere" = "button") {
    const panel = await sayMore(hz);
    await panel.findByText("Will be read at the next step");
    if (how === "button") fireEvent.click(panel.getByRole("button", { name: "Stop" }));
    if (how === "escape") fireEvent.keyDown(screen.getByLabelText(/^Message /), { key: "Escape" });
    if (how !== "elsewhere") {
      expect(await panel.findByText("Not read yet")).toBeInTheDocument();
      expect(panel.queryByRole("button", { name: "Send now" })).toBeNull();
    }
    await hz.end({ ending: "stopped" });
    expect(await panel.findByText("Answer 1")).toBeInTheDocument();
    await waitFor(() => expect(panel.getByRole("button", { name: "Send now" })).toBeEnabled());
    return panel;
  }

  it("wait after a Stop, and go out when the person says so", async () => {
    const hz = server();
    const panel = await stopped(hz);
    expect(hz.answered).toHaveLength(1);
    expect(screen.getByLabelText(/^Message /)).toBeEnabled();
    await expectAccessible(document.body);
    fireEvent.click(panel.getByRole("button", { name: "Send now" }));
    await waitFor(() => expect(hz.answered).toEqual(hz.sent.map((each) => each.request_id)));
    expect(panel.queryByText("Not read yet")).toBeNull();
    await hz.end();
    expect(await panel.findByText("Answer 2")).toBeInTheDocument();
    expect(hz.sent).toHaveLength(2);
  });

  it.each(["escape", "elsewhere"] as const)("wait after a Stop by %s too", async (how) => {
    const hz = server();
    const panel = await stopped(hz, how);
    expect(panel.getByText("Not read yet")).toBeInTheDocument();
    expect(hz.answered).toHaveLength(1);
  });

  it("are in the field again after a Stop when the person takes them back", async () => {
    const hz = server();
    const panel = await stopped(hz);
    fireEvent.click(panel.getByRole("button", { name: "Take back" }));
    await waitFor(() => expect(screen.getByLabelText(/^Message /)).toHaveValue("Leave Friday free"));
    expect(hz.leaves).toEqual([hz.sent[1]?.request_id]);
    expect(panel.queryByText("Not read yet")).toBeNull();
    expect(hz.answered).toHaveLength(1);
  });

  it("go along with what the person writes after the Stop", async () => {
    const hz = server();
    const panel = await stopped(hz);
    await write("And Monday too");
    await waitFor(() => expect(hz.sent.map((each) => each.message)).toContain("And Monday too"));
    await waitFor(() => expect(hz.answered[1]).toBe(hz.sent[1]?.request_id));
    expect(hz.sent[2]?.when_busy).toBe("steer");
    expect(panel.queryByText("Not read yet")).toBeNull();
    expect(await panel.findByText("Will be read at the next step")).toBeInTheDocument();
  });

  it("can be sent with a button beside Stop, which is there only when something is written", async () => {
    server();
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    const panel = await chat();
    await panel.findByRole("button", { name: "Stop" });
    expect(panel.queryByRole("button", { name: "Send" })).toBeNull();
    fireEvent.change(screen.getByLabelText(/^Message /), { target: { value: "Leave Friday free" } });
    expect(panel.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    fireEvent.click(panel.getByRole("button", { name: "Send" }));
    expect(await panel.findByText("Will be read at the next step")).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Send" })).toBeNull();
  });

  it("say so where they stand when hz does not take them, and never come back into the field by themselves", async () => {
    const hz = server({ refuses: true });
    const panel = await sayMore(hz);
    expect(await panel.findByText("Not sent:")).toBeInTheDocument();
    expect(panel.getByRole("button", { name: "Try again" })).toBeEnabled();
    expect(panel.getAllByText("Leave Friday free")).toHaveLength(1);
    expect(screen.getByLabelText(/^Message /)).toHaveValue("");
    expect(panel.queryByText("Will be read at the next step")).toBeNull();
    await hz.end();
    expect(await panel.findByText("Answer 1")).toBeInTheDocument();
    expect(hz.answered).toHaveLength(1);
  });

  it("are answered once when hz has them and its word about that got lost", async () => {
    const hz = server({ drops: true });
    const panel = await sayMore(hz);
    await waitFor(() => expect(hz.sent).toHaveLength(2));
    expect(screen.getByLabelText(/^Message /)).toHaveValue("");
    await hz.end();
    await waitFor(() => expect(hz.answered).toHaveLength(2));
    expect(hz.sent).toHaveLength(2); // the record shows that hz has them
    expect(hz.answered[1]).toBe(hz.sent[1]?.request_id);
    expect(panel.getAllByText("Leave Friday free")).toHaveLength(1);
  });

  it("are not mixed with what the person has typed on, and hold their place", async () => {
    const hz = server({ refuses: true });
    const panel = await sayMore(hz);
    fireEvent.change(screen.getByLabelText(/^Message /), { target: { value: "Something else" } });
    expect(await panel.findByText("Not sent:")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Message /)).toHaveValue("Something else");
    expect(panel.getAllByText("Leave Friday free")).toHaveLength(1);
    // What is sent now waits behind it, and nothing overtakes.
    await write("Something else");
    expect(await panel.findByText("Queued · after the one above")).toBeInTheDocument();
    await expectAccessible(document.body);
    fireEvent.click(panel.getByRole("button", { name: "Leave it" }));
    expect(screen.getByLabelText(/^Message /)).toHaveValue("Leave Friday free");
    expect(panel.queryByText("Not sent:")).toBeNull();
  });

  it("reach hz in the order in which they were sent, each once, though it is slow to take the first", async () => {
    let take = () => {};
    const hz = server(
      {},
      new Promise<void>((done) => {
        take = done;
      }),
    );
    renderAt(`/?chat=${sessionId}`);
    for (const words of ["Sort my week", "Leave Friday free", "Monday is full"]) await write(words);
    expect(screen.getByLabelText(/^Message /)).toHaveValue("");
    expect(hz.sent).toEqual([]);
    take();
    await waitFor(() => expect(hz.sent).toHaveLength(3));
    expect(hz.sent.map((each) => each.message)).toEqual(["Sort my week", "Leave Friday free", "Monday is full"]);
  });

  it("wait behind a message that never reached hz", async () => {
    let lost = () => {};
    const hz = server(
      {},
      new Promise<void>((_done, fail) => {
        lost = () => fail(new TypeError("Load failed"));
      }),
    );
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    await write("Leave Friday free");
    lost();
    const panel = await chat();
    expect(await panel.findByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(await panel.findByText("Queued · after the one above")).toBeInTheDocument();
    expect(hz.sent).toEqual([]);
  });

  it("wait for the person after a reload that came before hz had them, and are the same message", async () => {
    const hz = server();
    hz.add({ id: "one", role: "user", text: "Sort my week" });
    hz.add({ id: "reply-one", role: "assistant", text: "Sorted" });
    const meanwhile = [{ request_id: "two", message: "Leave Friday free", at, steers: true }];
    const nothing = { text: "", pending: null, agentPending: null, checkInRequest: null };
    const kept = JSON.stringify({ version: 1, session_id: sessionId, saved_at: Date.now(), ...nothing, meanwhile });
    sessionStorage.setItem(DRAFT_PREFIX + sessionId, kept);
    localStorage.setItem(DRAFT_PREFIX + sessionId, kept);
    renderAt(`/?chat=${sessionId}`);
    expect(await screen.findByText("Waiting for you")).toBeInTheDocument();
    expect(hz.sent).toEqual([]);
    await waitFor(() => expect(screen.getByRole("button", { name: "Send now" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Send now" }));
    await waitFor(() => expect(hz.answered).toEqual(["two"]));
    expect(hz.sent[0]).toMatchObject({ request_id: "two", when_busy: "steer" });
  });

  it("wait for an answer of their own when a place was picked for them", async () => {
    const hz = server();
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    await waitFor(() => expect(hz.answered).toHaveLength(1));
    act(() => setFirst(sessionId, { place: "mcp-0a", name: "Tickets", isNew: false }));
    await write("What is open?");
    expect(screen.getByLabelText(/^Message /)).toHaveValue("What is open?");
    expect(hz.sent).toHaveLength(1);
  });
});
