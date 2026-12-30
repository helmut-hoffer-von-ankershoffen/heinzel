// Stop stands in the place of Send while an answer is written; Escape does the same. The server here ends the turn as
// the real one does: the wish is recorded, and the answer that was asked for comes back with what was done.

import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { base } from "@/test/chat";
import { dataRights } from "@/test/dataRights";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = "2026-11-14T09:00:00Z";
const sonnet = { model: "claude-sonnet-5-6", title: "Sonnet 5.6", effort: "low", effort_title: "Low" };

type Row = { id: string; role: string; text: string; ending?: string; status?: string; origin?: string };

/**
 * `held`: the answer that was stopped comes only on `release`. `refused`: the first attempt ends before it began.
 * `finishing`: what has begun and ends first. `hangs`: the request for the answer never comes back, only Stop does.
 * `slow`: hz takes the message only on `accept`.
 */
function server({
  turn = null as string | null,
  hears = true,
  held = false,
  refused = false,
  finishing = "",
  hangs = false,
  slow = false,
} = {}) {
  let accept = () => {};
  const taken = slow ? new Promise<void>((resolve) => (accept = resolve)) : Promise.resolve();
  const messages: Row[] = turn ? [{ id: turn, role: "user", text: "Sort my week", origin: "cli" }] : [];
  const stops: string[] = [];
  let running = turn;
  let hear = hears;
  let refuse = refused;
  const waiting: Array<() => void> = [];
  const release = () => {
    for (const resolve of waiting.splice(0)) resolve();
  };
  const reply = (id: string): Row => ({
    id: `reply-${id}`,
    role: "assistant",
    text: "Two days are sorted.\n\n```sh\nrm -rf ~/",
    status: "interrupted",
    ending: "stopped",
  });
  const row = (item: Row, index: number) => ({ seq: index + 1, at, ...item });
  const { calls } = mockApi({
    ...base,
    "/api/system/runner/chat/heinzel-actions": () => [],
    ...dataRights(helmi),
    "/api/heinzel/chat-model": {
      ...{ session_id: helmi, chosen: null, next: sonnet, usual: sonnet, problem: null, limit: null },
      models: [
        {
          usable: true,
          why_not: "",
          usual_effort: "low",
          ...sonnet,
          line: "",
          efforts: [{ effort: "low", title: "Low" }],
        },
      ],
    },
    "/api/heinzel/sessions": {
      sessions: [{ session_id: helmi, name: "Helmi", state: "awake", last_seq: 1, updated_at: at }],
    },
    "/api/heinzel/session": () => {
      const rows = messages.map(row);
      return {
        session_id: helmi,
        heinzel_id: helmi,
        name: "Helmi",
        messages: rows,
        queue_head: running ? { ...rows.find((item) => item.id === running), status: "pending" } : null,
      };
    },
    "/api/heinzel/chat": async (request: Request) => {
      const body = await request.clone().json();
      await taken;
      messages.push({ id: body.request_id, role: "user", text: body.message, origin: "web-session" });
      running = body.request_id;
      return { session_id: helmi, request_id: body.request_id, disposition: "accepted", inbox_position: 1 };
    },
    "/api/heinzel/answer-chat": async (request: Request) => {
      const { request_id } = await request.clone().json();
      await new Promise<void>((resolve) => waiting.push(resolve));
      if (refuse) {
        refuse = false;
        running = null;
        return { status: 400, body: { error: "Claude Code is not signed in." } };
      }
      if (!messages.some((row) => row.id === `reply-${request_id}`)) messages.push(reply(request_id));
      if (running === request_id) running = null;
      return { session_id: helmi, request_id, message: { seq: 99, at, ...reply(request_id) } };
    },
    "/api/heinzel/chat-turn-state": (request: Request) => {
      const id = new URL(request.url).searchParams.get("request_id");
      const live = running === id;
      const status = live ? "unresolved" : messages.some((row) => row.id === `reply-${id}`) ? "completed" : "pending";
      return { session_id: helmi, request_id: id, status, running: live, tools: 0 };
    },
    "/api/heinzel/stop-chat-turn": async (request: Request) => {
      const { request_id } = await request.clone().json();
      stops.push(request_id);
      if (!hear) {
        hear = true;
        return { status: 503, body: { error: "busy" } };
      }
      if (!refuse) {
        messages.push(reply(request_id));
        if (!held) running = null;
      }
      if (!held && !hangs) release();
      const answer = held || refuse ? null : { seq: 99, at, ...reply(request_id) };
      return { session_id: helmi, request_id, stopping: true, answer, finishing: finishing ? [finishing] : [] };
    },
  });
  return { calls, stops, messages, release, accept: () => accept() };
}

/** Why the newest answer ended, under it; the words are said in a live region too. */
const ending = async (words: string) =>
  await waitFor(() => expect(document.querySelector("[data-turn-ending]")).toHaveTextContent(words));
const said = () => document.querySelector("[data-stop-said]");
const chat = async () => within(await screen.findByRole("complementary", { name: "Chat" }));

async function send(text: string) {
  const user = userEvent.setup();
  const panel = await chat();
  await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
  await user.type(panel.getByLabelText("Message Helmi"), text);
  await user.click(panel.getByRole("button", { name: "Send" }));
  return { user, panel };
}

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("stopping an answer", () => {
  it("puts Stop in the place of Send, marks what was written and frees the composer", async () => {
    const { stops, messages } = server();
    renderAt(`/doctor?chat=${helmi}`);
    const { user, panel } = await send("Sort my week");
    const stop = await panel.findByRole("button", { name: "Stop" });
    expect(panel.queryByRole("button", { name: "Send" })).toBeNull();
    await waitFor(() => expect(stop).toBeEnabled());
    await user.click(stop);
    await ending("Stopped by you");
    expect(panel.getByText("Two days are sorted.")).toBeInTheDocument();
    // `rm -rf ~/old` was cut off there: a command that may be half of one can't be put into the terminal.
    expect(panel.getByText("rm -rf ~/")).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: /rm -rf/ })).toBeNull();
    expect(panel.queryByText("Interrupted")).toBeNull();
    expect(stops).toHaveLength(1);
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
    expect(panel.getByRole("button", { name: "Send" })).toBeInTheDocument();
    await expectAccessible(document.body);
    await user.click(panel.getByRole("button", { name: "Go on" }));
    await waitFor(() => expect(messages.at(-1)).toMatchObject({ role: "user", text: "Go on" }));
  });

  it("stops on Escape, once, and leaves the key alone while nothing runs", async () => {
    const { stops } = server();
    renderAt(`/doctor?chat=${helmi}`);
    const { user, panel } = await send("Sort my week");
    await waitFor(() => expect(panel.getByRole("button", { name: "Stop" })).toBeEnabled());
    await user.keyboard("{Escape}");
    await ending("Stopped by you");
    await user.keyboard("{Escape}");
    expect(stops).toHaveLength(1);
  });

  it("closes what is open first on Escape, and stops the answer last", async () => {
    const { stops } = server();
    renderAt(`/doctor?chat=${helmi}`);
    const user = userEvent.setup();
    const panel = await chat();
    await waitFor(() => expect(panel.getByLabelText("Message Helmi")).toBeEnabled());
    await user.type(panel.getByLabelText("Message Helmi"), "Sort my week");
    await user.click(await panel.findByRole("button", { name: /what Helmi answers with$/ }));
    // The answer begins behind the open pane, as when a Shortcut sends the text (ADR 0170).
    (panel.getByLabelText("Message Helmi").closest("form") as HTMLFormElement).requestSubmit();
    await waitFor(() => expect(panel.getByRole("button", { name: "Stop", hidden: true })).toBeEnabled());
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "What Helmi answers with" })).toBeNull());
    expect(stops).toEqual([]);
    await user.keyboard("{Escape}");
    await ending("Stopped by you");
    expect(stops).toHaveLength(1);
  });

  it("counts from the press on Send, before hz has the message, and needs nothing but its own answer", async () => {
    const { stops, messages, accept, release } = server({ slow: true, hangs: true });
    renderAt(`/doctor?chat=${helmi}`);
    const { user, panel } = await send("Sort my week");
    await user.click(await panel.findByRole("button", { name: "Stop" }));
    expect(panel.getByText(/^Stopping…/, { selector: "[data-doing]" })).toBeInTheDocument();
    expect(stops).toEqual([]); // hz can't stop what it does not know yet
    accept();
    await ending("Stopped by you");
    expect(stops).toEqual([messages[0]?.id]);
    expect(panel.getByLabelText("Message Helmi")).toBeEnabled();
    await user.type(panel.getByLabelText("Message Helmi"), "Only Monday");
    await user.click(panel.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(messages.at(-1)).toMatchObject({ role: "user", text: "Only Monday" }));
    release(); // the stopped request comes back at last, and the new answer with it: each is shown once
    await waitFor(() => expect(panel.getAllByText("Two days are sorted.")).toHaveLength(2));
    expect(panel.getAllByText("Sort my week")).toHaveLength(1);
  });

  it("names the change that ends first, and sends the next message by itself once it has", async () => {
    const { stops, messages, release } = server({ held: true, finishing: "Save the note" });
    renderAt(`/doctor?chat=${helmi}`);
    const { user, panel } = await send("Sort my week");
    await user.click(await panel.findByRole("button", { name: "Stop" }));
    await panel.findByText("Stopping, once this is done: Save the note");
    await user.type(panel.getByLabelText("Message Helmi"), "Only Monday");
    await user.click(panel.getByRole("button", { name: "Send" }));
    expect(panel.getByLabelText("Message Helmi")).toHaveValue("");
    expect(panel.getByText("Only Monday")).toBeInTheDocument();
    expect(panel.getByText("Queued · after the one above")).toBeInTheDocument();
    expect(messages.filter((row) => row.role === "user")).toHaveLength(1);
    release();
    await waitFor(() => expect(messages.at(-1)).toMatchObject({ role: "user", text: "Only Monday" }));
    expect(panel.getByLabelText("Message Helmi")).toHaveValue("");
    expect(messages.filter((row) => row.text === "Only Monday")).toHaveLength(1);
    expect(stops).toHaveLength(1);
  });

  it("sends the next message as it was, and keeps what is typed on before the change has ended", async () => {
    const { messages, release } = server({ held: true, finishing: "Save the note" });
    renderAt(`/doctor?chat=${helmi}`);
    const { user, panel } = await send("Sort my week");
    await user.click(await panel.findByRole("button", { name: "Stop" }));
    await user.type(panel.getByLabelText("Message Helmi"), "Only Monday{Enter} and Tue");
    release();
    await ending("Stopped by you");
    await waitFor(() => expect(messages.at(-1)).toMatchObject({ role: "user", text: "Only Monday" }));
    expect(panel.getByLabelText("Message Helmi")).toHaveValue(" and Tue");
    expect(messages.filter((row) => row.role === "user")).toHaveLength(2);
  });

  it("says to a screen reader that it stops, and then that it was stopped", async () => {
    const { release } = server({ held: true });
    renderAt(`/doctor?chat=${helmi}`);
    const { user, panel } = await send("Sort my week");
    const stop = await panel.findByRole("button", { name: "Stop" });
    await waitFor(() => expect(stop).toBeEnabled());
    const region = said(); // there before it says anything: one that appears with its words is often not read out
    expect(region).toHaveAttribute("role", "status");
    expect(region).toBeEmptyDOMElement();
    await user.click(stop);
    await waitFor(() => expect(region).toHaveTextContent("Stopping…"));
    release();
    await waitFor(() => expect(region).toHaveTextContent("Stopped by you"));
    expect(said()).toBe(region);
  });

  it("says once that nothing came of it, and leaves out hz's own sentence about that", async () => {
    const { messages } = server();
    messages.push({ id: "old", role: "user", text: "Sort my week", origin: "web-session" });
    const text = "You stopped this answer. Nothing was done yet.";
    messages.push({ id: "r", role: "assistant", text, status: "interrupted", ending: "stopped" });
    renderAt(`/doctor?chat=${helmi}`);
    await ending("Stopped by you");
    expect(screen.queryByText(text)).toBeNull();
    expect((await chat()).getByRole("button", { name: "Go on" })).toBeEnabled();
  });

  it("does not say it of an answer that was stopped before the chat was opened", async () => {
    const { messages } = server();
    messages.push({ id: "old", role: "user", text: "Sort my week", origin: "web-session" });
    messages.push({ id: "r", role: "assistant", text: "Two days.", status: "interrupted", ending: "stopped" });
    renderAt(`/doctor?chat=${helmi}`);
    await ending("Stopped by you");
    expect(said()).toBeEmptyDOMElement();
  });

  it("starts anew when the same message is tried again after a Stop", async () => {
    const { stops, release } = server({ refused: true, held: true });
    renderAt(`/doctor?chat=${helmi}`);
    const { user, panel } = await send("Sort my week");
    await waitFor(() => expect(panel.getByRole("button", { name: "Stop" })).toBeEnabled());
    await user.click(panel.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(stops).toHaveLength(1));
    release(); // hz refused the access before the turn began
    await user.click(await panel.findByRole("button", { name: "Try again" }));
    const again = await panel.findByRole("button", { name: "Stop" });
    expect(again).toBeEnabled();
    expect(said()).toBeEmptyDOMElement();
    await user.click(again);
    await waitFor(() => expect(stops).toHaveLength(2));
    expect(stops[1]).toBe(stops[0]); // the very same message
    release();
    await ending("Stopped by you");
  });

  it("stops an answer that another window or the terminal asked for", async () => {
    const { stops } = server({ turn: "cli-1" });
    renderAt(`/doctor?chat=${helmi}`);
    const panel = await chat();
    await userEvent.click(await panel.findByRole("button", { name: "Stop" }));
    await ending("Stopped by you");
    expect(stops).toEqual(["cli-1"]);
  });

  it("says that a Stop was not heard, and can be pressed again", async () => {
    const { stops } = server({ hears: false });
    renderAt(`/doctor?chat=${helmi}`);
    const { user, panel } = await send("Sort my week");
    await waitFor(() => expect(panel.getByRole("button", { name: "Stop" })).toBeEnabled());
    await user.click(panel.getByRole("button", { name: "Stop" }));
    expect(await panel.findByText("hz did not hear the Stop. Press it again.")).toBeInTheDocument();
    await user.click(panel.getByRole("button", { name: "Stop" }));
    await ending("Stopped by you");
    expect(stops).toHaveLength(2);
  });
});
