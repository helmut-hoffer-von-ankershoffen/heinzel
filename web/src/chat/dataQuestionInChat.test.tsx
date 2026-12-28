// A press on a Heinzel's question in its chat (ADR 0193): the answer goes on with the message hz wrote for it, nothing
// is sent twice, and what the person was writing stays.
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";
import { dataRights } from "@/test/dataRights";
import { shell } from "@/test/fixtures";
import { posted, sessionId } from "@/test/heinzelPage";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const question = { id: `data-${"a".repeat(32)}`, kind: "work-items" as const };
const REQUEST = `data-answer-${"c".repeat(32)}`;
const WORDS = "Yes, you may read my work items in this chat until 16:52.";
const asked = [
  { id: "message-1", seq: 1, role: "user", text: "What are you working on?", status: "completed" },
  { id: "r", seq: 2, role: "assistant", turn_id: "t", text: "I need your answer below.", status: "completed" },
];
const base = (rights = dataRights(sessionId, { questions: [question] })) => ({
  ...shell,
  "/api/heinzel/session": { session_id: sessionId, heinzel_id: sessionId, name: "Pip", messages: asked },
  "/api/system/runner/chat/heinzel-actions": () => [],
  ...rights,
});

beforeEach(() => {
  localStorage.clear();
  sessionStorage.setItem("hz.token", "test-token");
});

it("answers hz's own message at once and keeps the words in the composer", async () => {
  const { calls } = mockApi({
    ...base(),
    "/api/heinzel/answer-data-question": () => ({ request_id: REQUEST, message: WORDS }),
    "/api/heinzel/answer-chat": () => ({
      session_id: sessionId,
      request_id: REQUEST,
      message: { id: "r2", seq: 4, role: "assistant", text: "Two are open.", status: "completed" },
    }),
  });
  renderAt(`/heinzel?chat=${sessionId}`);
  const card = await screen.findByRole("region", { name: "Pip wants to read your work items." });
  const box = await screen.findByLabelText(/^Message /);
  fireEvent.change(box, { target: { value: "And then" } });
  fireEvent.click(within(card).getByRole("button", { name: "For an hour" }));
  await waitFor(() => expect(posted(calls, "/heinzel/answer-chat")).toHaveLength(1));
  const [answer] = posted(calls, "/heinzel/answer-chat");
  expect(await answer?.json()).toEqual({ session_id: sessionId, request_id: REQUEST });
  expect(posted(calls, "/heinzel/chat")).toEqual([]);
  await waitFor(() => expect(box).toBeEnabled());
  expect(box).toHaveValue("And then");
});

it("asks nothing while a message of the person's own is not settled", async () => {
  mockApi({ ...base(), "/api/heinzel/chat": () => ({ status: 503, body: { error: "away" } }) });
  renderAt(`/heinzel?chat=${sessionId}`);
  await screen.findByRole("region", { name: "Pip wants to read your work items." });
  fireEvent.change(await screen.findByLabelText(/^Message /), { target: { value: "Never mind" } });
  const chat = within(screen.getByRole("complementary", { name: "Chat" }));
  fireEvent.click(chat.getByRole("button", { name: "Send" }));
  await screen.findByRole("button", { name: "Try again" });
  expect(screen.queryByRole("region", { name: "Pip wants to read your work items." })).not.toBeInTheDocument();
});
