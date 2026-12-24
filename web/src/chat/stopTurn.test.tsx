// Stop stands in the place of Send while an answer is written; Escape does the same. The server here ends the turn as
// the real one does: the wish is recorded, and the answer that was asked for comes back with what was done.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { base } from "@/test/chat";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = "2026-11-14T09:00:00Z";

type Row = { id: string; role: string; text: string; ending?: string; status?: string; origin?: string };

function server({ turn = null as string | null, hears = true } = {}) {
  const messages: Row[] = turn ? [{ id: turn, role: "user", text: "Sort my week", origin: "cli" }] : [];
  const stops: string[] = [];
  let running = turn;
  let hear = hears;
  const waiting: Array<() => void> = [];
  const reply = (id: string): Row => ({
    id: `reply-${id}`,
    role: "assistant",
    text: "Two days are sorted.",
    status: "interrupted",
    ending: "stopped",
  });
  const row = (item: Row, index: number) => ({ seq: index + 1, at, ...item });
  const { calls } = mockApi({
    ...base,
    "/api/system/runner/chat/heinzel-actions": () => [],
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
      messages.push({ id: body.request_id, role: "user", text: body.message, origin: "web-session" });
      running = body.request_id;
      return { session_id: helmi, request_id: body.request_id, disposition: "accepted", inbox_position: 1 };
    },
    "/api/heinzel/answer-chat": async (request: Request) => {
      const { request_id } = await request.clone().json();
      await new Promise<void>((resolve) => waiting.push(resolve));
      return { session_id: helmi, request_id, message: { seq: 99, at, ...reply(request_id) } };
    },
    "/api/heinzel/chat-turn-state": (request: Request) => {
      const id = new URL(request.url).searchParams.get("request_id");
      const live = running === id;
      return { session_id: helmi, request_id: id, status: live ? "unresolved" : "completed", running: live, tools: 0 };
    },
    "/api/heinzel/stop-chat-turn": async (request: Request) => {
      const { request_id } = await request.clone().json();
      stops.push(request_id);
      if (!hear) {
        hear = true;
        return { status: 503, body: { error: "busy" } };
      }
      messages.push(reply(request_id));
      running = null;
      for (const resolve of waiting.splice(0)) resolve();
      return { session_id: helmi, request_id, stopping: true };
    },
  });
  return { calls, stops, messages };
}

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
    expect(await panel.findByText("Stopped by you")).toBeInTheDocument();
    expect(panel.getByText("Two days are sorted.")).toBeInTheDocument();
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
    expect(await panel.findByText("Stopped by you")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(stops).toHaveLength(1);
  });

  it("stops an answer that another window or the terminal asked for", async () => {
    const { stops } = server({ turn: "cli-1" });
    renderAt(`/doctor?chat=${helmi}`);
    const panel = await chat();
    await userEvent.click(await panel.findByRole("button", { name: "Stop" }));
    expect(await panel.findByText("Stopped by you")).toBeInTheDocument();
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
    expect(await panel.findByText("Stopped by you")).toBeInTheDocument();
    expect(stops).toHaveLength(2);
  });
});
