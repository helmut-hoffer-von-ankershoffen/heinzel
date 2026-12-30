// Messages that wait on a slow line (ADR 0157): what becomes of them when a word of hz gets lost, after a Stop, when the
// person takes them back or goes elsewhere, and when something new has come. Made up.
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { dropSessionToken } from "@/api/token";
import { forgetThings, setFirst } from "@/chat/add/things";
import * as background from "@/chat/carry";
import { entryOf, keepMessage } from "@/chat/keptMessages";
import { frame } from "@/test/chat";
import { shell } from "@/test/fixtures";
import { keptMessages, otherWindow } from "@/test/keptMessage";
import { ownComputer } from "@/test/ownComputer";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessionId = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const other = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const at = () => new Date().toISOString();
const store = `hz.durable.composer.${sessionId}`;
type Row = { id: string; seq: number; role: string; text: string; at?: string; ending?: string; turn_id?: string };
type Sent = { request_id: string; message: string; when_busy: string; auth: string | null };

beforeEach(ownComputer);
afterEach(() => {
  cleanup();
  forgetThings();
  sessionStorage.clear();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

type Taken = { status: number; body: object } | "network" | undefined;
/** `take`: called for each message before hz answers; hz has it unless `lose` says so. */
function server(take: (body: Sent, nth: number) => Promise<Taken> | Taken = () => undefined, rows: Row[] = []) {
  const got: Sent[] = [];
  const taken = new Map<string, string>();
  const answered: string[] = [];
  const leaves: string[] = [];
  const stops: string[] = [];
  const delayed = { response: null as Promise<void> | null, running: 0, card: false };
  const now = { foreign: rows.length ? rows[0]?.id : undefined, stateSlow: null as Promise<void> | null };
  let end: (more?: object) => void = () => {};
  const add = (row: Omit<Row, "seq">) => rows.push({ ...row, seq: rows.length + 1 });
  const over = (id: string) => rows.some((row) => row.id === `reply-${id}`);
  mockApi({
    ...shell,
    "/api/heinzel/web-searches": () => ({
      session_id: sessionId,
      question: delayed.card
        ? { kind: "search", id: "search-1", words: "test", goes_to: "Anthropic", asked_at: at() }
        : null,
      turns: [],
    }),
    "/api/heinzel/session": () => ({
      session_id: sessionId,
      name: "Bruno",
      profile_revision: 1,
      state: "awake",
      last_seq: rows.length,
      messages: rows.map((row) => ({ at: at(), status: "completed", ...row })),
      queue_head:
        rows
          .filter((row) => row.role === "user" && !over(row.id) && !leaves.includes(row.id))
          .map((row) => ({ at: at(), status: "pending", ...row }))[0] ?? null,
    }),
    "/api/heinzel/chat": async (request: Request) => {
      const body = { ...(await request.json()), auth: request.headers.get("Authorization") };
      got.push(body);
      const said = await take(body, got.length);
      const digest = JSON.stringify([body.message, body.when_busy]);
      const prior = taken.get(body.request_id);
      // as `accept_within`: the same id with other terms is refused
      if (prior && prior !== digest)
        return { status: 400, body: { error: "This request already identifies a different accepted message" } };
      if (said === "network") throw new TypeError("Load failed");
      if (said && !("has" in said.body)) return said;
      if (!prior) {
        taken.set(body.request_id, digest);
        add({ id: body.request_id, role: "user", text: body.message });
      }
      if (said) return said; // hz has it, and its word is lost behind an error of the way
      return { session_id: sessionId, request_id: body.request_id, disposition: "queued", inbox_position: rows.length };
    },
    "/api/heinzel/stop-chat-turn": async (request: Request) => {
      stops.push((await request.json()).request_id);
      return { session_id: sessionId, finishing: [] };
    },
    "/api/heinzel/chat-turn-state": async (request: Request) => {
      const request_id = new URL(request.url).searchParams.get("request_id") ?? "";
      if (now.stateSlow) await now.stateSlow;
      const known = rows.some((row) => row.id === request_id);
      if (!known) return { status: 404, body: { error: "Unknown message" } };
      const running = now.foreign === request_id && !over(request_id);
      const status = leaves.includes(request_id)
        ? "abandoned"
        : over(request_id)
          ? "completed"
          : running
            ? "unresolved"
            : "pending";
      // The server already answered. Only delivery of this snapshot is delayed.
      if (running && delayed.response) {
        delayed.running++;
        await delayed.response;
      }
      return { session_id: sessionId, request_id, turn_id: `turn-${request_id}`, status, running, tools: 0 };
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
            end = (more = {}) => {
              const row = { id: `reply-${request_id}`, role: "assistant", text: `Answer ${answered.length}`, ...more };
              add(row);
              const message = { at: at(), status: "completed", ...row, seq: rows.length };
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
  return { got, rows, answered, leaves, stops, now, delayed, add, end: (more?: object) => act(async () => end(more)) };
}

const gate = () => {
  let open = () => {};
  const passed = new Promise<void>((done) => {
    open = done;
  });
  return { passed, open };
};
const field = () => screen.getByLabelText(/^Message /) as HTMLTextAreaElement;
const chat = async () => within(await screen.findByRole("complementary", { name: "Chat" }));
async function write(text: string) {
  const composer = await screen.findByLabelText(/^Message /);
  await waitFor(() => expect(composer).toBeEnabled());
  fireEvent.change(composer, { target: { value: text } });
  fireEvent.keyDown(composer, { key: "Enter" });
}
const settle = (ms = 500) => act(async () => new Promise((done) => setTimeout(done, ms)));
function tellOthers() {
  const channel = new BroadcastChannel("hz.heinzel");
  channel.postMessage({ ids: null });
  setTimeout(() => channel.close(), 50);
}
const reread = async () => {
  await act(async () => tellOthers());
  await settle(200);
};
const texts = (hz: { got: Sent[] }) => hz.got.map((each) => each.message);

it("a message whose taking got lost behind an error of the way does not jam the chat", async () => {
  // `_at_once` in _between_chats.py: 424 "away" once hz may have it; a proxy before hz says 502 as well.
  const hz = server((body, nth) =>
    body.when_busy === "steer" && nth === 2
      ? { status: 424, body: { error: "The connection broke off on the way", code: "away", has: true } }
      : undefined,
  );
  renderAt(`/?chat=${sessionId}`);
  await write("Sort my week");
  await waitFor(() => expect(hz.answered).toHaveLength(1));
  await write("Leave Friday free");
  await waitFor(() => expect(hz.got).toHaveLength(2));
  await hz.end();
  await reread();
  const panel = await chat();
  expect(panel.getAllByText("Leave Friday free")).toHaveLength(1);
  await write("And Monday");
  await settle();
  const stuck = panel.queryByText("Queued · after the one above") !== null;
  const way = panel.queryByRole("button", { name: "Leave it" }) !== null;
  // either it goes, or the person can settle what is in its way
  expect({ gone: texts(hz).includes("And Monday"), stuckWithoutAWay: stuck && !way }).toEqual({
    gone: true,
    stuckWithoutAWay: false,
  });
});

it("words sent before a Stop do not go out by themselves after it, also when a message with a connector waits behind them", async () => {
  const hz = server(undefined, [{ id: "phone", seq: 1, role: "user", text: "from the phone" }]);
  renderAt(`/?chat=${sessionId}`);
  const panel = await chat();
  await panel.findByRole("button", { name: "Stop" });
  await write("Send it to Ada");
  await waitFor(() => expect(hz.got).toHaveLength(1));
  act(() => setFirst(sessionId, { place: "mcp-0a", name: "Tickets", isNew: false }));
  await write("What is open?");
  fireEvent.click(await panel.findByRole("button", { name: "Stop" }));
  await waitFor(() => expect(hz.stops).toEqual(["phone"]));
  hz.add({ id: "reply-phone", role: "assistant", text: "I had begun", ending: "stopped", turn_id: "turn-phone" });
  await reread();
  await settle(900);
  expect(hz.answered).toEqual([]); // nobody said that either goes out
  expect(texts(hz)).toEqual(["Send it to Ada"]);
});

it("words that the person took back after a Stop are not sent when the line gets free", async () => {
  const slow = gate();
  const hz = server((body) => (body.message === "First more" ? slow.passed.then(() => undefined) : undefined));
  renderAt(`/?chat=${sessionId}`);
  await write("Sort my week");
  await waitFor(() => expect(hz.answered).toHaveLength(1));
  await write("First more");
  await write("Second more");
  const panel = await chat();
  fireEvent.click(await panel.findByRole("button", { name: "Stop" }));
  await hz.end({ ending: "stopped" });
  fireEvent.click(await panel.findByRole("button", { name: /Take back|Back to the field|Take/ }));
  await waitFor(() => expect(field().value).toContain("Second more"));
  slow.open();
  await settle();
  // sent before it was taken back is all right as long as hz has set it aside
  const second = hz.got.filter((each) => each.message === "Second more").map((each) => each.request_id);
  expect(second.filter((id) => !hz.leaves.includes(id))).toEqual([]);
});

it("a yes typed before an answer is not sent as the reply to that answer (behind a message that did not arrive)", async () => {
  const lost = gate();
  const hz = server(async (_body, nth) => {
    if (nth !== 1) return undefined;
    await lost.passed;
    return "network";
  });
  hz.add({ id: "old", role: "user", text: "Porto" });
  hz.add({ id: "reply-old", role: "assistant", text: "Shall I save Porto as your place?" });
  renderAt(`/?chat=${sessionId}`);
  await write("What is on today?");
  await write("Yes");
  lost.open();
  const panel = await chat();
  fireEvent.click(await panel.findByRole("button", { name: "Try again" }));
  await waitFor(() => expect(hz.answered).toHaveLength(1));
  await settle();
  await hz.end({ text: "Nothing. Shall I set your theme to dark mode?" });
  await settle();
  const yes = hz.rows.findIndex((row) => row.text === "Yes");
  expect(hz.rows[yes - 1]?.text ?? "").not.toContain("dark mode"); // an offer made after it was typed
});

it("a yes that waited while the chat was closed does not answer an offer made since", async () => {
  const hz = server();
  const long = new Date(Date.now() - 9 * 3_600_000).toISOString();
  hz.add({ id: "old", role: "user", text: "Porto", at: long });
  hz.add({ id: "reply-old", role: "assistant", text: "Shall I save Porto as your place?", at: long });
  hz.add({ id: "phone", role: "user", text: "Tidy up" });
  hz.add({ id: "reply-phone", role: "assistant", text: "Shall I add a note that you moved out?" });
  const kept = { version: 1, session_id: sessionId, saved_at: Date.now() - 8 * 3_600_000, text: "", pending: null };
  const outbox = [{ request_id: "waits-1", message: "Yes", at: long }];
  const value = JSON.stringify({ ...kept, agentPending: null, checkInRequest: null, outbox });
  localStorage.setItem(store, value);
  sessionStorage.setItem(store, value);
  renderAt(`/?chat=${sessionId}`);
  await screen.findByText("Shall I add a note that you moved out?");
  await settle();
  expect(texts(hz)).toEqual([]);
});

it("a message sent on a slow line reaches hz though the person goes to another chat at once", async () => {
  const slow = gate();
  const hz = server(undefined, [{ id: "phone", seq: 1, role: "user", text: "from the phone" }]);
  hz.now.stateSlow = slow.passed;
  const { router } = renderAt(`/?chat=${sessionId}`);
  await screen.findByText("from the phone");
  await write("Call Ada");
  expect(field()).toHaveValue("");
  await act(async () => router.navigate(`/?chat=${other}`));
  slow.open();
  await settle(900);
  expect(texts(hz)).toEqual(["Call Ada"]);
});

it("a yes sent on a slow line, the chat left, and a new offer made since", async () => {
  const slow = gate();
  const hz = server(undefined, [{ id: "phone", seq: 1, role: "user", text: "Tidy up" }]);
  hz.now.stateSlow = slow.passed;
  const { router } = renderAt(`/?chat=${sessionId}`);
  await screen.findByText("Tidy up");
  await write("Yes");
  await act(async () => router.navigate(`/?chat=${other}`));
  slow.open();
  hz.add({ id: "reply-phone", role: "assistant", text: "Shall I add a note that you moved out?" });
  await settle();
  expect(texts(hz)).toEqual([]);
  await act(async () => router.navigate(`/?chat=${sessionId}`));
  await screen.findByText("Shall I add a note that you moved out?");
  await settle(900);
  expect(texts(hz)).toEqual([]); // it was no answer to this offer
});

it("words in the line are not sent under the next sign-in", async () => {
  const slow = gate();
  const hz = server((body) => (body.message === "First more" ? slow.passed.then(() => undefined) : undefined));
  renderAt(`/?chat=${sessionId}`);
  await write("Sort my week");
  await waitFor(() => expect(hz.answered).toHaveLength(1));
  await write("First more");
  await write("Private to me");
  act(() => dropSessionToken());
  sessionStorage.setItem("hz.token", "somebody-else");
  act(() => window.dispatchEvent(new Event("focus")));
  slow.open();
  await settle();
  expect(hz.got.filter((each) => each.auth === "Bearer somebody-else").map((each) => each.message)).toEqual([]);
  expect(JSON.stringify({ ...sessionStorage, ...localStorage })).not.toContain("Private to me");
});

it("a second window that read the first one's waiting message does not call it unsent once the first has sent it", async () => {
  const slow = gate();
  const hz = server(undefined, [{ id: "phone", seq: 1, role: "user", text: "from the phone" }]);
  hz.now.stateSlow = slow.passed;
  const nothing = { text: "", pending: null, agentPending: null, checkInRequest: null };
  const outbox = [{ request_id: "waits-1", message: "Call Ada", at: at() }]; // as the shared text of the Mac app has it
  sessionStorage.setItem(
    store,
    JSON.stringify({ version: 1, session_id: sessionId, saved_at: Date.now(), ...nothing, outbox }),
  );
  renderAt(`/?chat=${sessionId}`);
  const panel = await chat();
  await panel.findByText("Call Ada");
  // the first window hands it to the running answer; then that ends, and the message is answered there
  const body = { request_id: "waits-1", message: "Call Ada", when_busy: "steer", session_id: sessionId };
  await act(async () =>
    fetch(new Request("http://localhost/api/heinzel/chat", { method: "POST", body: JSON.stringify(body) })),
  );
  hz.add({ id: "reply-phone", role: "assistant", text: "Answer to the phone", turn_id: "turn-phone" });
  hz.add({ id: "reply-waits-1", role: "assistant", text: "Ada is called", turn_id: "turn-waits-1" });
  await reread();
  slow.open();
  await settle(900);
  expect(panel.queryByText(/already identifies a different/)).toBeNull();
  expect(panel.queryByText(/Not sent/)).toBeNull();
  expect(panel.getAllByText("Call Ada")).toHaveLength(1);
});

const press = async (name: string) => fireEvent.click(await (await chat()).findByRole("button", { name }));
const PHONE: Row = { id: "phone", seq: 1, role: "user", text: "Tidy up" };
/** Another window's answer runs, and how it stands is not read yet: what is sent now waits. */
async function behindThePhone(...words: string[]) {
  const slow = gate();
  const hz = server(undefined, [{ ...PHONE }]);
  hz.now.stateSlow = slow.passed;
  const opened = renderAt(`/?chat=${sessionId}`);
  await screen.findByText("Tidy up");
  for (const each of words) await write(each);
  expect(field()).toHaveValue("");
  return { hz, slow, ...opened };
}

describe("what goes by itself, and what waits for the person", () => {
  it.each([
    ["Yes", "completed"],
    ["Ja, bitte!", "stopped"],
  ])("holds %s across a new offer in a %s answer, even when the person sends more", async (words, ending) => {
    const { hz, slow } = await behindThePhone(words);
    const text = "Shall I set your theme to dark mode?";
    hz.add({ id: "reply-phone", role: "assistant", text, ending, turn_id: "turn-phone" });
    await reread();
    slow.open();
    await screen.findByText(text);
    expect(texts(hz)).toEqual([]);
    await write("What is on today?");
    await waitFor(() => expect(texts(hz)).toEqual(["What is on today?"]));
    expect(screen.getByText("Waiting for you")).toBeInTheDocument();
    fireEvent.change(field(), { target: { value: "half a draft" } });
    await press("Take back");
    await waitFor(() => expect(field().value).toContain(words));
    expect(field().value).toContain("half a draft");
    expect(texts(hz)).toEqual(["What is on today?"]);
  });

  it("goes though the answer it was sent behind has come meanwhile", async () => {
    const { hz, slow } = await behindThePhone("And the kitchen");
    hz.add({ id: "reply-phone", role: "assistant", text: "Tidied up", turn_id: "turn-phone" });
    slow.open();
    await reread();
    await waitFor(() => expect(hz.answered).toHaveLength(1));
    expect(texts(hz)).toEqual(["And the kitchen"]);
  });

  it("stands there with two buttons once an answer has come that the person had not seen, and goes with a press", async () => {
    const { hz, slow } = await behindThePhone("Yes");
    hz.add({ id: "reply-phone", role: "assistant", text: "Tidied up", turn_id: "turn-phone" });
    hz.add({ id: "tablet", role: "user", text: "And Porto?" });
    hz.add({ id: "reply-tablet", role: "assistant", text: "Shall I book Porto?", turn_id: "turn-tablet" });
    slow.open();
    await reread();
    const panel = await chat();
    expect(await panel.findByText("Waiting for you")).toBeInTheDocument();
    await settle();
    expect(texts(hz)).toEqual([]);
    await expectAccessible(document.body);
    // It holds nothing up: what is written now, with that offer in view, goes past it.
    await write("Lisbon rather");
    await waitFor(() => expect(texts(hz)).toEqual(["Lisbon rather"]));
    expect(panel.getByText("Waiting for you")).toBeInTheDocument();
    await press("Send now");
    await waitFor(() => expect(texts(hz)).toEqual(["Lisbon rather", "Yes"]));
  });

  it("goes after a Stop when it was sent after that Stop, and takes along what waited before it", async () => {
    const { hz, slow } = await behindThePhone();
    slow.open();
    await press("Stop");
    await waitFor(() => expect(hz.stops).toEqual(["phone"]));
    await write("Only the kitchen");
    hz.add({ id: "reply-phone", role: "assistant", text: "Half", ending: "stopped", turn_id: "turn-phone" });
    await reread();
    await waitFor(() => expect(texts(hz)).toEqual(["Only the kitchen"]));
  });
});

describe("a message whose way went wrong", () => {
  it("goes once more as the very same message when hz never had it, behind the answer that ran", async () => {
    const hz = server((_body, nth) => (nth === 2 ? "network" : undefined));
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    await waitFor(() => expect(hz.answered).toHaveLength(1));
    await write("Leave Friday free");
    await write("And Monday");
    await settle();
    expect(texts(hz)).toEqual(["Sort my week", "Leave Friday free"]); // not again and again on a bad line
    await hz.end();
    await waitFor(() =>
      expect(texts(hz)).toEqual(["Sort my week", "Leave Friday free", "Leave Friday free", "And Monday"]),
    );
    expect(hz.got[2]).toEqual(hz.got[1]);
    expect(hz.rows.filter((row) => row.role === "user").map((row) => row.text)).toEqual([
      ...["Sort my week", "Leave Friday free", "And Monday"],
    ]);
  });

  it("is the same message for hz after hz refused it, and goes into the answer that runs", async () => {
    const hz = server((_body, nth) => (nth === 2 ? { status: 503, body: { error: "busy" } } : undefined));
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    await waitFor(() => expect(hz.answered).toHaveLength(1));
    await write("Leave Friday free");
    await press("Try again");
    await waitFor(() => expect(hz.got).toHaveLength(3));
    expect(hz.got[2]).toEqual(hz.got[1]);
    await waitFor(() => expect(screen.queryByText(/Not sent/)).toBeNull());
  });

  it("is not refused when another window gave it to hz in other terms", async () => {
    const hz = server((_body, nth) =>
      nth === 2
        ? { status: 400, body: { error: "This request already identifies a different accepted message" } }
        : undefined,
    );
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    await waitFor(() => expect(hz.answered).toHaveLength(1));
    const id = "00000000-0000-4000-8000-000000000001";
    vi.spyOn(crypto, "randomUUID").mockReturnValue(id);
    hz.add({ id, role: "user", text: "Leave Friday free" });
    await write("Leave Friday free");
    await settle();
    expect(screen.queryByText(/Not sent|already identifies/)).toBeNull();
    expect((await chat()).getAllByText("Leave Friday free")).toHaveLength(1);
  });
});

describe("a message that is taken back", () => {
  it("is in the field again while it waits, with its connector, and never goes", async () => {
    const { hz, slow } = await behindThePhone();
    act(() => setFirst(sessionId, { place: "mcp-0a", name: "Tickets", isNew: false }));
    await write("What is open?");
    expect(document.querySelector(".chat-panel-composer")).not.toHaveTextContent("Tickets");
    await press("Take back");
    await waitFor(() => expect(field()).toHaveValue("What is open?"));
    expect(document.querySelector(".chat-panel-composer")).toHaveTextContent("Tickets");
    slow.open();
    await settle();
    expect(texts(hz)).toEqual([]);
  });

  it("is set aside at hz when it was on its way in that moment", async () => {
    const slow = gate();
    const hz = server((body) => (body.message === "First more" ? slow.passed.then(() => undefined) : undefined));
    renderAt(`/?chat=${sessionId}`);
    await write("Sort my week");
    await waitFor(() => expect(hz.answered).toHaveLength(1));
    await write("First more");
    await press("Stop");
    await hz.end({ ending: "stopped" });
    await press("Take back");
    await waitFor(() => expect(field()).toHaveValue("First more"));
    slow.open();
    await waitFor(() => expect(hz.leaves).toEqual([hz.got[1]?.request_id]));
  });

  it("in another window goes from here neither", async () => {
    const { hz, slow } = await behindThePhone("Yes");
    const [key] = Object.keys(localStorage).filter((each) => each.startsWith(`${store}/`));
    act(() => otherWindow(sessionId, key?.split("/")[1] ?? ""));
    expect(screen.queryByText("Yes")).toBeNull();
    slow.open();
    await settle();
    expect(texts(hz)).toEqual([]);
  });
});

/** Await the actual background callbacks before returning to the chat, which would cancel them. */
function departures() {
  const calls = vi.spyOn(background, "carry");
  return () =>
    Promise.all(
      calls.mock.calls.flatMap(([, id], index) => (id === sessionId ? [calls.mock.results[index]?.value] : [])),
    );
}

it.each([
  ["here", "Yes"],
  ["away", "Yes"],
  ["card away", "Yes"],
  ["here", "Paßt"],
  ["here", "Passt"],
  ["away", "PAẞT"],
  ["card away", "Paßt"],
  ["here", "I agree"],
  ["here", "Sounds good"],
])("a stale running response never sends a queued confirmation (%s, %s)", async (where, words) => {
  const done = departures();
  const slow = gate();
  const hz = server(undefined, [{ ...PHONE }]);
  hz.delayed.response = slow.passed;
  const { router } = renderAt(`/?chat=${sessionId}`);
  await screen.findByText("Tidy up");
  await write(words);
  if (where !== "here") {
    hz.delayed.running = 0;
    await act(async () => router.navigate(`/?chat=${other}`));
  }
  await waitFor(() => expect(hz.delayed.running).toBeGreaterThan(0));
  expect(texts(hz)).toEqual([]);
  if (where === "card away") hz.delayed.card = true;
  else
    hz.add({
      id: "reply-phone",
      role: "assistant",
      text: "Done. Shall I set your theme to dark mode?",
      turn_id: "turn-phone",
    });
  await act(async () => {
    slow.open();
    await done();
  });
  if (where === "here") await screen.findByRole("button", { name: "Stop" });
  expect(texts(hz)).toEqual([]);
  if (where !== "here") await act(async () => router.navigate(`/?chat=${sessionId}`));
  const panel = await chat();
  await panel.findByText("Waiting for you");
  expect(panel.getAllByText(words)).toHaveLength(1);
  expect(panel.getByRole("button", { name: "Send now" })).toBeInTheDocument();
  await press("Take back");
  await waitFor(() => expect(field()).toHaveValue(words));
  expect(texts(hz)).toEqual([]);
});

const messageRow = (text: string) => {
  const row = screen.getByText(text).closest<HTMLElement>('[data-message-speaker="you"]');
  if (!row) throw new Error("Missing message row");
  return within(row);
};

it.each([
  ["Yes", "Send it"],
  ["Send it", "Yes"],
])("with %s then %s held, Send now sends only the words in its row", async (first, last) => {
  const { hz, slow } = await behindThePhone(first, last);
  slow.open();
  await screen.findByRole("button", { name: "Stop" });
  await waitFor(() => expect(screen.getAllByText("Waiting for you")).toHaveLength(2));
  expect(texts(hz)).toEqual([]);
  const selected = keptMessages(sessionId).find(({ request }) => request.message === last).request;
  fireEvent.click(messageRow(last).getByRole("button", { name: "Send now" }));
  await waitFor(() => expect(hz.got).toHaveLength(1));
  expect(texts(hz)).toEqual([last]);
  expect(hz.got[0]?.request_id).toBe(selected.request_id);
  expect(messageRow(first).getByText("Waiting for you")).toBeInTheDocument();
  fireEvent.click(messageRow(first).getByRole("button", { name: "Take back" }));
  await waitFor(() => expect(field()).toHaveValue(first));
  expect(texts(hz)).toEqual([last]);
});

it.each(["Take back", "Send now"])("%s on a confirmation leaves the ordinary draft beside it alone", async (action) => {
  const hz = server();
  for (const [id, message] of [
    ["one", "Yes"],
    ["two", "And the kitchen"],
  ] as const)
    keepMessage(sessionId, id, "outbox", { request_id: id, message, at: at() });
  renderAt(`/?chat=${sessionId}`);
  await waitFor(() => expect(screen.getAllByText("Waiting for you")).toHaveLength(2));
  const button = messageRow("Yes").getByRole("button", { name: action });
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button);
  if (action === "Send now") await waitFor(() => expect(texts(hz)).toEqual(["Yes"]));
  else await waitFor(() => expect(field()).toHaveValue("Yes"));
  expect(messageRow("And the kitchen").getByText("Waiting for you")).toBeInTheDocument();
  expect(entryOf(sessionId, "two")?.place).toBe("outbox");
});

it.each(["Take back", "Send now"])("%s on a group of ordinary drafts excludes confirmations", async (action) => {
  const hz = server(undefined, [{ ...PHONE }]);
  for (const [id, message] of [
    ["one", "And the kitchen"],
    ["two", "Paßt"],
    ["three", "And the garden"],
  ] as const)
    keepMessage(sessionId, id, "outbox", { request_id: id, message, at: at() });
  renderAt(`/?chat=${sessionId}`);
  await screen.findByRole("button", { name: "Stop" });
  const row = messageRow("And the garden");
  expect(messageRow("And the kitchen").getByText("Together · 1 of 2")).toBeInTheDocument();
  expect(messageRow("Paßt").queryByText(/together/i)).toBeNull();
  const button = row.getByRole("button", { name: action });
  expect(button).toHaveAccessibleDescription("2 messages together");
  fireEvent.click(button);
  if (action === "Send now") await waitFor(() => expect(texts(hz)).toEqual(["And the kitchen", "And the garden"]));
  else await waitFor(() => expect(field()).toHaveValue("And the kitchen\n\nAnd the garden"));
  expect(messageRow("Paßt").getByText("Waiting for you")).toBeInTheDocument();
  expect(entryOf(sessionId, "two")?.place).toBe("outbox");
});

it("a confirmation does not keep an ordinary follow-up from the running answer after leaving", async () => {
  const done = departures();
  const { hz, slow, router } = await behindThePhone("Send it", "And the kitchen");
  await act(async () => router.navigate(`/?chat=${other}`));
  await act(async () => {
    slow.open();
    await done();
  });
  expect(texts(hz)).toEqual(["And the kitchen"]);
  await act(async () => router.navigate(`/?chat=${sessionId}`));
  await screen.findByText("Waiting for you");
  await press("Take back");
  await waitFor(() => expect(field()).toHaveValue("Send it"));
  expect(texts(hz)).toEqual(["And the kitchen"]);
});

it("a confirmation held in another window needs a fresh press once this window can send", async () => {
  const { hz, slow } = await behindThePhone("Yes");
  const [key] = Object.keys(localStorage).filter((each) => each.startsWith(`${store}/`));
  const id = key?.split("/")[1] ?? "";
  act(() => otherWindow(sessionId, id, "outbox", { message: "Yes", held: true, unseen: true }));
  await screen.findByText("Waiting for you");
  expect(screen.getByRole("button", { name: "Send now" })).toBeDisabled();
  slow.open();
  await screen.findByRole("button", { name: "Stop" });
  expect(texts(hz)).toEqual([]);
  await press("Send now");
  await waitFor(() => expect(texts(hz)).toEqual(["Yes"]));
  expect(hz.got[0]?.request_id).toBe(id);
});

it("a lost confirmation is still available and does not go again when the running answer ends", async () => {
  const hz = server((_body, nth) => (nth === 2 ? "network" : undefined));
  renderAt(`/?chat=${sessionId}`);
  await write("Tidy up");
  await waitFor(() => expect(hz.answered).toHaveLength(1));
  await write("Yes");
  await screen.findByText("Waiting for you");
  expect(texts(hz)).toEqual(["Tidy up", "Yes"]);
  await hz.end({ text: "Shall I set your theme to dark mode?" });
  await screen.findByText("Shall I set your theme to dark mode?");
  await press("Send now");
  await waitFor(() => expect(texts(hz)).toEqual(["Tidy up", "Yes", "Yes"]));
  expect(hz.got[2]).toEqual(hz.got[1]);
});

it("after three departures during one slow read the held message goes exactly once by Send now", async () => {
  const slow = gate();
  const hz = server((_body, nth) => (nth > 1 ? { status: 503, body: { error: "busy" } } : undefined), [{ ...PHONE }]);
  hz.now.stateSlow = slow.passed;
  const { router } = renderAt(`/?chat=${sessionId}`);
  await screen.findByText("Tidy up");
  await write("Call Ada");
  const done = departures();
  for (const to of [other, sessionId, other, sessionId, other]) await act(async () => router.navigate(`/?chat=${to}`));
  await act(async () => {
    slow.open();
    expect(await done()).toHaveLength(3);
  });
  expect(texts(hz)).toEqual([]);
  await act(async () => router.navigate(`/?chat=${sessionId}`));
  expect(await screen.findAllByText("Call Ada")).toHaveLength(1);
  await screen.findByText("Waiting for you");
  await screen.findByRole("button", { name: "Stop" });
  expect(texts(hz)).toEqual([]);
  await press("Send now");
  await waitFor(() => expect(texts(hz)).toEqual(["Call Ada"]));
  const id = hz.got[0]?.request_id ?? "";
  await waitFor(() => expect(entryOf(sessionId, id)?.request).toMatchObject({ accepted: true }));
  expect(screen.queryByText(/Waiting for you|Not sent/)).toBeNull();
});

it("a late error in a chat that was left cannot undo a known acceptance", async () => {
  const slow = gate();
  const hz = server(async () => {
    await slow.passed;
    return { status: 503, body: { error: "busy" } };
  }, [{ ...PHONE }]);
  const read = gate();
  hz.now.stateSlow = read.passed;
  const { router } = renderAt(`/?chat=${sessionId}`);
  await screen.findByText("Tidy up");
  await write("Call Ada");
  await act(async () => router.navigate(`/?chat=${other}`));
  read.open();
  await waitFor(() => expect(texts(hz)).toEqual(["Call Ada"]));
  const id = hz.got[0]?.request_id ?? "";
  const accepted = { request_id: id, message: "Call Ada", steers: true, accepted: true };
  keepMessage(sessionId, id, "meanwhile", accepted);
  await act(async () => slow.open());
  expect(entryOf(sessionId, id)).toMatchObject({ place: "meanwhile", request: accepted });
});

it("a message with a file or a connector goes too when the person has left the chat, as one of its own", async () => {
  const { hz, slow, router } = await behindThePhone();
  act(() => setFirst(sessionId, { place: "mcp-0a", name: "Tickets", isNew: false }));
  await write("What is open?");
  await act(async () => router.navigate(`/?chat=${other}`));
  slow.open();
  await waitFor(() => expect(hz.got).toMatchObject([{ message: "What is open?", when_busy: "follow_up" }]));
});

it("the words stay in the field and it is said when there is no room to keep them", async () => {
  const { hz } = await behindThePhone();
  fireEvent.change(field(), { target: { value: "Call Ada" } });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new DOMException("full", "QuotaExceededError");
  });
  fireEvent.keyDown(field(), { key: "Enter" });
  expect(field()).toHaveValue("Call Ada");
  expect(await screen.findByText(/could not preserve your message/)).toBeInTheDocument();
  expect(texts(hz)).toEqual([]);
});
