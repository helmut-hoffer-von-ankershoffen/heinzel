import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const sessionId = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const DAY = 86_400_000;
const now = Date.now();
const ago = (days: number, minutes = 0) => new Date(now - days * DAY + minutes * 60_000).toISOString();
/** Two messages a day, the last ones today. */
const said = Array.from({ length: 60 }, (_, day) => [
  { id: `q${day}`, seq: 2 * day + 1, role: "user", text: `Question ${day}`, at: ago(59 - day), status: "completed" },
  {
    id: `a${day}`,
    seq: 2 * day + 2,
    role: "assistant",
    text: `Answer ${day}`,
    at: ago(59 - day, 1),
    status: "completed",
  },
]).flat();
const section = (day: number, title = "") => ({
  ...{ place: 2 * day + 1, end: 2 * day + 2, at: ago(59 - day), until: ago(59 - day, 1), count: 2, kind: "talk" },
  ...{ title, by: title ? "person" : "", first: `Question ${day}`, jobs: [], runs: 0 },
});
const times = {
  ...{ session_id: sessionId, last: 120, zone: "UTC" },
  sections: Array.from({ length: 60 }, (_, day) => section(day, day === 59 ? "Plum cake" : "")),
  days: Array.from({ length: 60 }, (_, day) => ({
    day: ago(59 - day).slice(0, 10),
    place: 2 * day + 1,
    said: 1,
    runs: 0,
  })),
};
const base = {
  ...{ version: 1, session_id: sessionId, name: "Helmi", messages: said.slice(-50) },
  ...{ has_more: false, next_cursor: null, earlier_cursor: "older", set_aside: [] },
};
const around = (request: Request) => {
  const place = Number(new URL(request.url).searchParams.get("place"));
  if (!place) return base;
  const from = Math.max(0, place - 16);
  return {
    ...base,
    place,
    messages: said.slice(from, from + 50),
    next_cursor: "later",
    earlier_cursor: from ? "older" : null,
  };
};

beforeEach(() => vi.stubEnv("TZ", "UTC"));

const open = async (more: Record<string, unknown> = {}) => {
  const { calls } = mockApi({ ...shell, "/api/heinzel/session": around, "/api/heinzel/chat-times": times, ...more });
  renderAt(`/heinzel?chat=${sessionId}`);
  const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
  await chat.findByText("Answer 59");
  return { calls, chat };
};

it("goes from the date to a section that is not loaded, and back", async () => {
  const { chat } = await open();
  const date = await chat.findByRole("button", { name: /Go to another day/ });
  const back = () => chat.queryByRole("button", { name: "Back to where you were" });
  expect(back()).not.toBeInTheDocument();
  fireEvent.click(date);
  const panel = within(await screen.findByRole("dialog", { name: "Go back in time" }));
  fireEvent.click(panel.getByRole("button", { name: "First day" }));
  await chat.findByText("Question 0");
  expect(chat.queryByText("Answer 59")).not.toBeInTheDocument();
  await waitFor(() => expect(document.activeElement?.closest("#message-1")).not.toBeNull());
  // The way back stands beside the date, as long as it leads somewhere.
  expect(back()?.parentElement).toContainElement(chat.getByRole("button", { name: /Go to another day/ }));
  fireEvent.click(chat.getByRole("button", { name: "Newest messages" }));
  await chat.findByText("Answer 59");
  expect(back()).not.toBeInTheDocument();
});

it("tells a screen reader where one is, and goes to the ends by key", async () => {
  const { chat } = await open();
  const rail = await chat.findByRole("slider", { name: "Time in this chat" });
  expect(rail).toHaveAttribute("aria-valuemax", "59");
  expect(rail.getAttribute("aria-valuetext")).toMatch(/Question|Plum cake/);
  fireEvent.keyDown(rail, { key: "Home" });
  await chat.findByText("Question 0");
  fireEvent.keyDown(rail, { key: "End" });
  await chat.findByText("Answer 59");
});

it("shows a heading in the talk, and lets the person change it", async () => {
  const heading = vi.fn(async (request: Request) => ({ ...times, asked: await request.json() }));
  const { chat } = await open({ "/api/heinzel/chat-heading": heading });
  const line = await chat.findByRole("heading", { name: /· Plum cake$/ });
  // It belongs to the bubble, not to the middle of the talk.
  expect(line.closest("[data-message-time-row]")).toHaveTextContent("Question 59");
  fireEvent.click(chat.getByRole("button", { name: /Go to another day/ }));
  const panel = within(await screen.findByRole("dialog", { name: "Go back in time" }));
  fireEvent.click(panel.getByRole("button", { name: "Rename Plum cake" }));
  const field = panel.getByRole("textbox", { name: "Heading" });
  expect(field).toHaveValue("Plum cake");
  fireEvent.change(field, { target: { value: "Cake for Ada" } });
  fireEvent.click(panel.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(heading).toHaveBeenCalled());
});

it("leaves a short chat, and one of an older hz, as they were", async () => {
  const { chat } = await open({ "/api/heinzel/chat-times": { ...times, sections: times.sections.slice(-1) } });
  await new Promise((done) => setTimeout(done, 400));
  expect(chat.queryByRole("slider", { name: "Time in this chat" })).not.toBeInTheDocument();
  expect(chat.queryByRole("button", { name: /Go to another day/ })).not.toBeInTheDocument();
});

it("marks the word itself behind an emoji, and says that a damaged chat was not searched", async () => {
  const text = "\u{1F3B6}\u{1F3B6} the choir sings";
  const hit = { session_id: sessionId, place: 1, at: ago(59), who: "person", run: "", text, marks: [[7, 12]] };
  const find = vi.fn(() => ({ hits: [hit], total: 1, places: [], looked: 9, gone: 0, damaged: 1 }));
  const { chat } = await open({ "/api/heinzel/chat-find": find });
  const composer = chat.getByLabelText(/^Message /);
  composer.focus();
  fireEvent.keyDown(composer, { key: "f", metaKey: true });
  const search = within(await chat.findByRole("search", { name: "Search Heinzel chats" }));
  fireEvent.click(search.getByRole("button", { name: "Who, when and where" }));
  fireEvent.click(search.getByRole("button", { name: "All Heinzels" }));
  fireEvent.change(search.getByLabelText("Search messages"), { target: { value: "choir" } });
  const row = await search.findByRole("button", { name: /the choir sings/ });
  expect(row.querySelector("mark")).toHaveTextContent(/^choir$/);
  expect(row).toHaveTextContent(text);
  expect(search.getByText("One chat is damaged and could not be searched")).toBeInTheDocument();
});
