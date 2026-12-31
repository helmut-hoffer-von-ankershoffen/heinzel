// While no AI can answer, nothing that waits goes to hz or is asked for; once one can, it goes by itself. Made up.
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { queryClient } from "@/app/providers";
import { DRAFT_PREFIX } from "@/lib/keptDrafts";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const pip = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = new Date(Date.now() - 60_000).toISOString();
afterEach(() => {
  sessionStorage.clear();
  vi.unstubAllGlobals();
});

function hz(rows: { id: string; role: string; text: string }[], running?: string) {
  const now = { problem: null as string | null, stateRead: Promise.resolve() };
  const messages = () => rows.map((row, index) => ({ at, seq: index + 1, status: "completed", ...row }));
  const { calls } = mockApi({
    ...shell,
    "/api/heinzel/session": () => ({
      ...{ session_id: pip, name: "Pip", state: "awake", profile_revision: 1, last_seq: rows.length },
      ...{ messages: messages(), proposals: [], has_more: false },
      queue_head: messages().find((row) => row.role === "user" && !rows.some(({ id }) => id === `a-${row.id}`)) ?? null,
    }),
    "/api/heinzel/level": () => ({
      ...{ session_id: pip, level: "auto", provider: null, model: null, profile_revision: 1, limit: null },
      ...{
        problem: now.problem,
        runs_as: now.problem ? null : { provider: null, model: "a", effort: null, level: null },
      },
    }),
    "/api/ai/access/list": () => ({
      selected: "claude-code",
      options: [
        {
          ...{ name: "claude-code", title: "Claude Code", heinzels: true, models: [], fix: "claude auth login" },
          status: now.problem ? "not signed in" : "signed in",
        },
      ],
      uses: [],
    }),
    "/api/heinzel/chat-turn-state": async (request: Request) => {
      await now.stateRead;
      const request_id = new URL(request.url).searchParams.get("request_id");
      const over = rows.some(({ id }) => id === `a-${request_id}`);
      const runs = !over && request_id === running;
      const status = over ? "completed" : runs ? "unresolved" : "pending";
      return { session_id: pip, request_id, turn_id: `t-${request_id}`, status, running: runs, tools: 0 };
    },
    "/api/heinzel/chat": async (request: Request) => {
      const { request_id, message } = await request.json();
      rows.push({ id: request_id, role: "user", text: message });
      return { session_id: pip, request_id, disposition: "queued", inbox_position: rows.length };
    },
    "/api/stream/heinzel/answer-chat": () => new Promise(() => {}),
  });
  const posts = (path: string) => calls.filter(({ url, method }) => method === "POST" && url.includes(path)).length;
  return { now, posts };
}
const settle = () => act(async () => new Promise((done) => setTimeout(done, 300)));

it("asks for the answer to words that hz has already only once an AI can answer", async () => {
  const { now, posts } = hz([{ id: "said", role: "user", text: "Sent a moment ago" }]);
  now.problem = "Nobody is signed in to it";
  const nothing = { text: "", pending: null, agentPending: null, checkInRequest: null };
  const meanwhile = [{ request_id: "said", message: "Sent a moment ago", at, accepted: true, steers: true }];
  const kept = { version: 1, session_id: pip, saved_at: Date.now(), ...nothing, meanwhile };
  sessionStorage.setItem(DRAFT_PREFIX + pip, JSON.stringify(kept));
  const client = queryClient();
  renderAt(`/?chat=${pip}`, client);
  await screen.findByText(/needs you to sign in/);
  await settle();
  expect(posts("answer-chat")).toBe(0);
  now.problem = null;
  await act(async () => client.invalidateQueries());
  await waitFor(() => expect(posts("answer-chat")).toBe(1), { timeout: 3000 });
});

it("gives hz a message that could not go yet only once an AI can answer", async () => {
  const rows = [{ id: "phone", role: "user", text: "from the phone" }];
  const { now, posts } = hz(rows, "phone");
  let read = () => {};
  now.stateRead = new Promise<void>((done) => {
    read = done;
  });
  const client = queryClient();
  renderAt(`/?chat=${pip}`, client);
  await screen.findByText("from the phone");
  const field = await screen.findByLabelText(/^Message /);
  fireEvent.change(field, { target: { value: "Sent a moment ago" } });
  fireEvent.keyDown(field, { key: "Enter" });
  expect(await screen.findByText("Queued · after the one above")).toBeInTheDocument();
  now.problem = "Nobody is signed in to it";
  rows.push({ id: "a-phone", role: "assistant", text: "Done" });
  await act(async () => client.invalidateQueries());
  await screen.findByText(/needs you to sign in/);
  read();
  await settle();
  expect(posts("/heinzel/chat")).toBe(0);
  now.problem = null;
  await act(async () => client.invalidateQueries());
  await waitFor(() => expect(posts("answer-chat")).toBe(1), { timeout: 3000 });
});
