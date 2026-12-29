// Under each message of the person: how long ago, going back to before it, copying it (ADR 0242). The server here keeps
// a small talk, as the real one does, so a test asks what counts afterwards, not which button was pressed.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { base } from "@/test/chat";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const back = "rewind-0123456789abcdef";
const day = (hour: number) => `2026-11-14T${String(hour).padStart(2, "0")}:00:00Z`;
type Sent = { path: string; body: Record<string, unknown> };

/** A talk of `count` questions, each with its answer; `more` is what hz says about each question. */
function talk(count: number, more: Record<number, object> = {}, done: string[] = []) {
  let start: number | null = null;
  const sent: Sent[] = [];
  const all = Array.from({ length: count }, (_, index) => [
    {
      id: `ask-${index}`,
      seq: 2 * index + 1,
      role: "user",
      text: `Question ${index}`,
      at: day(index + 1),
      ...more[index],
    },
    { id: `reply-${index}`, seq: 2 * index + 2, role: "assistant", text: `Answer ${index}`, at: day(index + 1) },
  ]).flat();
  const heard = (path: string, answer: (body: Record<string, unknown>) => unknown) => async (request: Request) => {
    const body = await request.clone().json();
    sent.push({ path, body });
    return answer(body);
  };
  mockApi({
    ...base,
    "/api/heinzel/sessions": {
      sessions: [{ session_id: helmi, name: "Helmi", state: "awake", last_seq: 9, updated_at: day(9) }],
    },
    "/api/heinzel/messages": { messages: [crew("Before", 1), crew("After", 3)] },
    "/api/heinzel/session": () => ({
      session_id: helmi,
      heinzel_id: helmi,
      name: "Helmi",
      messages: all.filter((message) => start === null || message.seq < start),
      ...(start === null
        ? {}
        : { rewound: { rewind_id: back, away: [{ since: day((start + 1) / 2), until: day(12) }] } }),
    }),
    "/api/heinzel/rewind-chat": heard("rewind", ({ message_id, dry_run }) => {
      const at = all.findIndex((message) => message.id === message_id);
      const goes = all.slice(at);
      if (!dry_run) start = all[at]?.seq ?? null;
      return {
        session_id: helmi,
        rewind_id: dry_run ? "" : back,
        messages: goes.length,
        exchanges: goes.length / 2,
        done,
        text: all[at]?.text,
        things: (all[at] as { things?: object[] } | undefined)?.things ?? [],
        pointed: [],
      };
    }),
    "/api/heinzel/undo-rewind": heard("undo", () => {
      start = null;
      return { session_id: helmi, messages: 0, exchanges: 0 };
    }),
  });
  renderAt("/doctor");
  return sent;
}

const crew = (text: string, hour: number) => ({
  message_id: `crew-${text}`,
  line: "line",
  from: { id: "hz-other", name: "Mira" },
  to: [{ id: helmi, name: "Helmi" }],
  at: day(hour),
  text,
  reached: [],
});

const chat = async () => within(await screen.findByRole("complementary", { name: "Chat" }));
const rowOf = async (text: string) => {
  const bubble = await (await chat()).findByText(text);
  return bubble.closest("[data-message-time-row]") as HTMLElement;
};
const press = (row: HTMLElement, name: string) => fireEvent.click(within(row).getByRole("button", { name }));
const REWIND = "Rewind to before this message";
const field = async () => (await (await chat()).findByRole("textbox")) as HTMLTextAreaElement;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(day(6)));
});
afterEach(() => {
  vi.useRealTimers();
  sessionStorage.clear();
  localStorage.clear();
});

it("shows how long ago a message was, with the whole moment as hover word, and keeps its place free", async () => {
  talk(3);
  const row = await rowOf("Question 1");
  expect(row.querySelector("[data-message-time]")).toBeNull();
  expect(row.className).toContain("pb-8");
  act(() => row.focus());
  const time = row.querySelector("[data-message-time]") as HTMLElement;
  expect(time).toHaveTextContent("4 hours ago");
  expect(time.title).toMatch(/^Saturday 14 November 2026, \d\d:00$/);
  // Tab goes on into the row, which stays under the hand.
  const button = within(row).getByRole("button", { name: REWIND });
  expect(button.tabIndex).toBe(0);
  act(() => button.focus());
  expect(row.querySelector("[data-own-row='shown']")).not.toBeNull();
  fireEvent.keyDown(button, { key: "Escape" });
  expect(row.querySelector("[data-own-row='shown']")).toBeNull();
  await expectAccessible(row);
});

it("shows the row of one message on a tap, and has it under no answer", async () => {
  talk(2);
  const row = await rowOf("Question 0");
  expect(within(row).getByRole("button", { name: REWIND }).tabIndex).toBe(-1);
  fireEvent.click(row);
  expect(row.querySelector("[data-own-row='shown']")).not.toBeNull();
  expect((await rowOf("Question 1")).querySelector("[data-own-row='shown']")).toBeNull();
  expect((await rowOf("Answer 0")).querySelector("[data-own-row]")).toBeNull();
});

it("copies the words of an old message", async () => {
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  talk(3);
  press(await rowOf("Question 0"), "Copy this message");
  await waitFor(async () => expect(await navigator.clipboard.readText()).toBe("Question 0"));
  expect(user).toBeDefined();
});

it("keeps the pencil in the row of the newest message only", async () => {
  talk(2);
  const change = { name: "Change and ask again" };
  const newest = await rowOf("Question 1");
  expect(within(await rowOf("Question 0")).queryByRole("button", change)).toBeNull();
  fireEvent.click(within(newest).getByRole("button", change));
  expect(await field()).toHaveValue("Question 1");
});

it("takes the last exchange back at once, without a question, and its words stand in the field", async () => {
  const sent = talk(2);
  press(await rowOf("Question 1"), REWIND);
  await waitFor(async () => expect((await chat()).queryByText("Question 1", { selector: "p" })).toBeNull());
  expect(sent.map(({ body }) => [body.message_id, body.dry_run, body.seen])).toEqual([
    ["ask-1", true, undefined],
    ["ask-1", false, 2],
  ]);
  expect(await field()).toHaveValue("Question 1");
  expect((await chat()).queryByRole("alertdialog")).toBeNull();
  expect(await (await chat()).findByText("The chat went back. 2 messages no longer count.")).toBeVisible();
});

it("goes away on Cancel also where the browser answers a scroll with a promise, as newer ones do", async () => {
  const scroll = vi.fn(async () => undefined);
  const kept = Element.prototype.scrollIntoView;
  Element.prototype.scrollIntoView = scroll as unknown as typeof kept;
  try {
    talk(4);
    const view = await chat();
    press(await rowOf("Question 1"), REWIND);
    const asks = await view.findByRole("alertdialog", { name: "Go back to before this message?" });
    fireEvent.click(within(asks).getByRole("button", { name: "Cancel" }));
    expect(scroll).toHaveBeenCalled();
    expect(view.queryByRole("alertdialog")).toBeNull();
    expect(view.getByText("Answer 3")).toBeVisible();
  } finally {
    Element.prototype.scrollIntoView = kept;
  }
});

it("asks once when more goes, says how much and what stays done, and Undo brings it all back", async () => {
  const sent = talk(4, {}, ["Wrote a file", "After your yes: send a mail"]);
  const view = await chat();
  press(await rowOf("Question 1"), REWIND);
  const asks = await view.findByRole("alertdialog", { name: "Go back to before this message?" });
  expect(asks).toHaveTextContent("6 messages go, yours and the answers. Helmi no longer knows them.");
  expect(asks).toHaveTextContent("What Helmi did since stays done:");
  const stays = within(asks).getAllByRole("listitem");
  expect(stays.map((one) => one.textContent)).toEqual(["Wrote a file", "After your yes: send a mail"]);
  await expectAccessible(asks);
  fireEvent.click(within(asks).getByRole("button", { name: "Cancel" }));
  expect(view.queryByRole("alertdialog")).toBeNull();
  expect(sent).toHaveLength(1);

  press(await rowOf("Question 1"), REWIND);
  fireEvent.click(within(await view.findByRole("alertdialog")).getByRole("button", { name: "Rewind" }));
  await waitFor(() => expect(view.queryByText("Answer 3")).toBeNull());
  expect(view.getByText("Answer 0")).toBeVisible();
  expect(view.queryByText("After")).toBeNull();
  expect(await field()).toHaveValue("Question 1");

  fireEvent.click(view.getByRole("button", { name: "Undo" }));
  expect(await view.findByText("Answer 3")).toBeVisible();
  expect(await field()).toHaveValue("");
  expect(view.queryByText(/The chat went back/)).toBeNull();
});

it("never writes over what stands in the field, and Undo leaves that there", async () => {
  talk(2);
  const box = await field();
  fireEvent.change(box, { target: { value: "My own words" } });
  press(await rowOf("Question 1"), REWIND);
  await waitFor(() => expect(box).toHaveValue("Question 1\n\nMy own words"));
  fireEvent.click(await (await chat()).findByRole("button", { name: "Undo" }));
  await waitFor(() => expect(box).toHaveValue("My own words"));
});

it("puts the files of the message above the field again", async () => {
  const file = { id: "thing-1", name: "costs.csv", kind: "file", bytes: 10, here: true, given: day(2) };
  talk(2, { 1: { things: [file] } });
  press(await rowOf("Question 1"), REWIND);
  const view = await chat();
  await view.findByText(/The chat went back/);
  expect(view.getByText("costs.csv is added")).toBeInTheDocument();
});

it("says under the message why hz did not go back", async () => {
  talk(2);
  const refused = "Something new was said meanwhile. Look again before you go back";
  const answers = vi.mocked(fetch).getMockImplementation() as (request: Request) => Promise<Response>;
  vi.mocked(fetch).mockImplementation((request) =>
    String((request as Request).url).includes("rewind-chat")
      ? Promise.resolve(Response.json({ error: refused }, { status: 400 }))
      : answers(request as Request),
  );
  press(await rowOf("Question 1"), REWIND);
  expect(await (await chat()).findByText(`${refused}.`)).toHaveAttribute("role", "alert");
  expect((await chat()).getByText("Answer 1")).toBeVisible();
});

it("shows a message that has no id yet", async () => {
  mockApi({
    ...base,
    "/api/heinzel/sessions": {
      sessions: [{ session_id: helmi, name: "Helmi", state: "awake", last_seq: 1, updated_at: day(1) }],
    },
    "/api/heinzel/session": {
      session_id: helmi,
      heinzel_id: helmi,
      name: "Helmi",
      messages: [{ seq: 1, role: "assistant", text: "Good morning", at: day(1) }],
    },
  });
  renderAt("/doctor");
  expect(await (await chat()).findByText("Good morning")).toBeVisible();
});
