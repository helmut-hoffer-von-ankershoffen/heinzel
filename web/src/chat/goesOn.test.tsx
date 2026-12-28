// An answer that hz was cut off in while it had only looked goes on as soon as hz is back (ADR 0157).
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { shell } from "@/test/fixtures";
import { ownComputer } from "@/test/ownComputer";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessionId = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const at = new Date(Date.now() - 60_000).toISOString();
const asked = { id: "week", seq: 1, role: "user", text: "Sort my week", at, status: "pending", origin: "web-session" };

beforeEach(ownComputer);
afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
  vi.unstubAllGlobals();
});

/** `times`: how often hz is cut off again before the answer comes. `goes`: whether hz lets it go on, `most` times;
 * `stays`: it never comes to begin again. */
function server({ times = 0, goes = true, most = 5, stays = false } = {}) {
  const answers: string[] = [];
  let done = false;
  mockApi({
    ...shell,
    "/api/heinzel/session": () => ({
      session_id: sessionId,
      name: "Bruno",
      profile_revision: 1,
      messages: done
        ? [
            { ...asked, status: "completed" },
            { id: "r", seq: 9, role: "assistant", text: "Sorted.", at, status: "completed" },
          ]
        : [asked],
      queue_head: done ? null : asked,
    }),
    "/api/heinzel/chat-turn-state": () => ({
      session_id: sessionId,
      request_id: "week",
      status: done ? "completed" : "unresolved",
      running: false,
      tools: goes ? 0 : 1,
      goes_on: goes && !done && (stays || answers.length < most) ? (stays ? 1 : answers.length + 1) : null,
    }),
    "/api/heinzel/answer-chat": async (request: Request) => {
      answers.push((await request.clone().json()).request_id);
      if (answers.length <= times) return { status: 503, body: { error: "hz is restarting" } };
      done = true;
      return {
        session_id: sessionId,
        request_id: "week",
        message: { id: "r", seq: 9, role: "assistant", text: "Sorted.", at, status: "completed" },
      };
    },
  });
  return answers;
}

it("asks for the answer again by itself, and shows no failure", async () => {
  const answers = server();
  renderAt(`/?chat=${sessionId}`);
  const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
  expect(await chat.findByText("Sorted.")).toBeInTheDocument();
  expect(answers).toEqual(["week"]);
  expect(chat.queryByText("Not answered")).toBeNull();
});

it("asks as often as hz lets it, and then leaves it to the person", async () => {
  const answers = server({ times: 9, most: 2 });
  renderAt(`/?chat=${sessionId}`);
  const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
  expect(await chat.findByRole("button", { name: "Try again" }, { timeout: 5000 })).toBeInTheDocument();
  await waitFor(() => expect(answers).toHaveLength(2));
});

it("does not ask for ever when hz never comes to begin", async () => {
  const answers = server({ times: 99, stays: true });
  renderAt(`/?chat=${sessionId}`);
  const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
  expect(await chat.findByRole("button", { name: "Try again" }, { timeout: 12_000 })).toBeInTheDocument();
  expect(answers).toHaveLength(3);
}, 15_000);

it("asks for nothing when something may have been changed", async () => {
  const answers = server({ goes: false });
  renderAt(`/?chat=${sessionId}`);
  const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
  expect(await chat.findByRole("button", { name: "Try again" })).toBeInTheDocument();
  expect(answers).toEqual([]);
});
