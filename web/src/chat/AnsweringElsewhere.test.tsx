// A message sent from another surface (the Mac menu bar's quick entry) is answered by the host while the chat opens:
// the chat keeps its page fresh until the reply lands, then stops polling.

import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { base } from "@/test/chat";
import { dataRights } from "@/test/dataRights";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { ANSWERING_WINDOW_MS, answeringElsewhere } from "./DurableSession";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";

afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

describe("a reply answered elsewhere", () => {
  it("polls only for a recent queue head this tab did not send", () => {
    const now = Date.parse("2026-11-28T10:00:00Z");
    const head = { id: "menubar", at: new Date(now - 10_000).toISOString() };
    expect(answeringElsewhere(head, undefined, now)).toBe(2000);
    expect(answeringElsewhere(head, "menubar", now)).toBe(false);
    expect(answeringElsewhere(null, undefined, now)).toBe(false);
    const old = { id: "menubar", at: new Date(now - ANSWERING_WINDOW_MS - 1).toISOString() };
    expect(answeringElsewhere(old, undefined, now)).toBe(false);
    expect(answeringElsewhere({ id: "menubar", at: "not a date" }, undefined, now)).toBe(false);
  });

  it("shows the reply once the host records it, without a manual check", async () => {
    const at = new Date().toISOString();
    const question = { id: "menubar", seq: 1, role: "user", origin: "web-session", text: "Summarise today", at };
    const reply = { id: "reply", seq: 2, role: "assistant", origin: "web-session", text: "Three meetings today.", at };
    let reads = 0;
    const { calls } = mockApi({
      ...base,
      "/api/system/runner/chat/heinzel-actions": () => [],
      ...dataRights(helmi),
      "/api/heinzel/sessions": {
        sessions: [{ session_id: helmi, name: "Helmi", state: "awake", last_seq: 2, updated_at: at }],
      },
      "/api/heinzel/session": () => {
        reads++;
        const answered = reads > 1;
        return {
          session_id: helmi,
          heinzel_id: helmi,
          name: "Helmi",
          messages: answered ? [question, reply] : [question],
          queue_head: answered ? null : { ...question, status: "pending" },
        };
      },
      "/api/heinzel/chat-turn-state": { session_id: helmi, request_id: "menubar", status: "unresolved" },
    });
    renderAt("/doctor");
    const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await chat.findByText("Three meetings today.", {}, { timeout: 5000 })).toBeInTheDocument();
    await waitFor(() => expect(chat.queryByRole("region", { name: "Earlier message blocking the queue" })).toBeNull());
    expect(calls.filter((request) => new URL(request.url).pathname === "/api/heinzel/answer-chat")).toHaveLength(0);
  });
});
