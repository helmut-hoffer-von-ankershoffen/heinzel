// An answer that broke off: what the Heinzel had said and done by then stays, above "Not answered", also after a reload.
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it } from "vitest";
import { base } from "@/test/chat";
import { dataRights } from "@/test/dataRights";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const turn = `interactive-${"b".repeat(64)}`;
const at = "2026-11-14T09:00:00Z";
const did = {
  ...{ turn, language: "English", now: null },
  pieces: [
    {
      said: "I look at the timetable first.",
      steps: [{ kind: "page", count: 2 }],
      ...{ failed: 0, stopped: 0, running: 0, first: 4, last: 6 },
    },
  ],
};

afterEach(() => {
  cleanup();
  sessionStorage.clear();
  localStorage.clear();
});

/** A conversation whose newest message was begun and never answered; `running`: another window works on it right now. `broke`: its own words name what was done. */
function server({ running = false, broke = true } = {}) {
  const question = {
    id: "cli-1",
    seq: 1,
    role: "user",
    origin: "cli",
    text: "When does the train go?",
    at,
    ...(broke && { did }),
  };
  const reply = { id: "a-1", seq: 2, role: "assistant", origin: "cli", text: "The train goes at nine.", at };
  let over = false;
  mockApi({
    ...base,
    "/api/system/runner/chat/heinzel-actions": () => [],
    ...dataRights(helmi),
    "/api/heinzel/sessions": {
      sessions: [{ session_id: helmi, name: "Helmi", state: "awake", last_seq: 1, updated_at: at }],
    },
    "/api/heinzel/tool-activity": { session_id: helmi, items: [] },
    "/api/heinzel/session": async () => {
      const all = { session_id: helmi, heinzel_id: helmi, name: "Helmi" };
      if (!over)
        return { ...all, messages: [question], queue_head: { ...question, did: undefined, status: "pending" } };
      await new Promise((done) => setTimeout(done, 200)); // hz takes a moment to read it out
      return {
        ...all,
        messages: [
          { ...question, did: undefined },
          { ...reply, turn_id: turn, did },
        ],
        queue_head: null,
      };
    },
    "/api/heinzel/chat-turn-state": () => ({
      ...{ session_id: helmi, request_id: "cli-1", turn_id: turn, tools: 2 },
      ...(over ? { status: "completed", running: false } : { status: "unresolved", running }),
      ...(running ? { did, seconds: 4, step: 2, doing: "Read a page" } : { why: "The provider is busy." }),
    }),
    "/api/heinzel/done-calls": {
      answers: [
        {
          why: { turn, by: "person", at },
          calls: [4, 6].map((id) => ({
            ...{
              id,
              at,
              seconds: 1,
              tool: "web:fetch",
              title: "Read a page",
              about: `page ${id}`,
              status: "completed",
            },
          })),
        },
      ],
    },
    "/api/heinzel/commands": { able: true, running: [], ended: [] },
  });
  return {
    ends: () => {
      over = true;
    },
  };
}

it("keeps words and groups between the question and the reason, and they open", async () => {
  server();
  renderAt(`/doctor?chat=${helmi}`);
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  const why = await panel.findByText("Not answered:");
  const said = panel.getByText("I look at the timetable first.");
  const question = panel.getByText("When does the train go?");
  expect(question.compareDocumentPosition(said) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(said.compareDocumentPosition(why) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(said.closest("[data-message-speaker=you]")).toBeNull(); // they are no words of the person
  await userEvent.setup().click(panel.getByRole("button", { name: "2 pages read" }));
  expect(await panel.findAllByRole("button", { name: /^Read a page/ })).toHaveLength(2);
  expect(panel.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  await expectAccessible(document.body);
});

it("leaves them where they are while the answer that has come is still being read", async () => {
  const hz = server({ running: true, broke: false });
  renderAt(`/doctor?chat=${helmi}`);
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  await panel.findByRole("button", { name: "2 pages read" });
  await waitFor(() => expect(document.querySelector("[data-working-line]")).not.toBeNull());
  const gone: boolean[] = [];
  const looks = new MutationObserver(() => gone.push(document.querySelector("[data-did]") === null));
  looks.observe(document.body, { childList: true, subtree: true });
  hz.ends();
  expect(await panel.findByText("The train goes at nine.", {}, { timeout: 5000 })).toBeInTheDocument();
  looks.disconnect();
  expect(gone).not.toContain(true);
  expect(panel.getAllByText("I look at the timetable first.")).toHaveLength(1);
  await waitFor(() => expect(document.querySelector("[data-working-line]")).toBeNull());
});

it("shows them once while that answer is being worked on", async () => {
  server({ running: true });
  renderAt(`/doctor?chat=${helmi}`);
  const panel = within(await screen.findByRole("complementary", { name: "Chat" }));
  await waitFor(() => expect(document.querySelector("[data-working-line]")).not.toBeNull());
  await waitFor(() => expect(panel.getAllByText("I look at the timetable first.")).toHaveLength(1));
  expect(panel.queryByText("Not answered:")).toBeNull();
});
