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

/** The chat as hz keeps it: `asked` and what follows, and the question closed once the person wrote something else. */
function talk(since: Record<string, unknown>[] = []) {
  const messages: Record<string, unknown>[] = [...asked, ...since];
  let wrote = false;
  const rights = () =>
    dataRights(sessionId, wrote ? { closed: [{ ...question, turn_id: "t" }] } : { questions: [question] });
  mockApi({
    ...base(),
    "/api/heinzel/data-rights": () => rights()["/api/heinzel/data-rights"](),
    "/api/heinzel/session": () => ({ session_id: sessionId, heinzel_id: sessionId, name: "Pip", messages }),
    "/api/heinzel/chat": async (request: Request) => {
      const { request_id, message } = await request.json();
      wrote = true;
      const seq = messages.length + 1;
      const reply = { id: "r9", seq: seq + 1, role: "assistant", text: "A joke.", status: "completed" };
      messages.push({ id: request_id, seq, role: "user", text: message, status: "completed" }, reply);
      return { session_id: sessionId, request_id, message: reply };
    },
  });
}

const scheduled = [
  { id: "wake", seq: 3, role: "user", origin: "daemon", text: "Check in.", status: "completed" },
  { id: "woke", seq: 4, role: "assistant", turn_id: "w", text: "All quiet.", status: "completed" },
];

it.each([
  ["at once", []],
  ["after a scheduled message and its answer", scheduled],
])("says under the answer that asked that its question closed, written %s", async (_, since) => {
  talk(since);
  renderAt(`/heinzel?chat=${sessionId}`);
  await screen.findByRole("region", { name: "Pip wants to read your work items." });
  const chat = within(screen.getByRole("complementary", { name: "Chat" }));
  fireEvent.change(await screen.findByLabelText(/^Message /), { target: { value: "Tell me a joke." } });
  fireEvent.click(chat.getByRole("button", { name: "Send" }));
  await screen.findByText("A joke.");
  const line = await screen.findByText(/^Pip asked to read your work items\./);
  expect(screen.getByText("I need your answer below.").closest("[data-message-speaker]")).toContainElement(line);
  expect(screen.queryByRole("region", { name: "Pip wants to read your work items." })).not.toBeInTheDocument();
});
