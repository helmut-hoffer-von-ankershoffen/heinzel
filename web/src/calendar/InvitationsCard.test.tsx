import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { SchemaOpenInvitation } from "@/api/client";
import { eventStream, expectAccessible, mockApi } from "@/test/render";
import { UNDO_MS } from "./answer";
import { FIXTURES } from "./fixtures";
import { InvitationsCard } from "./InvitationsCard";
import { normalise } from "./meetings";

const NOW = Date.parse(FIXTURES.nothing?.now as string) / 1000;
const invite = (title: string | null, changes: Partial<SchemaOpenInvitation> = {}): SchemaOpenInvitation => ({
  id: `${title}`.padEnd(16, "0"),
  event: `event-${title}`,
  kind: "new",
  title,
  start: NOW + 7200,
  end: NOW + 9000,
  was: null,
  who: "Ada Example",
  where: null,
  repeats: false,
  url: "https://calendar.example.com/e",
  day: { kind: "free", title: null, start: null, end: null },
  ...changes,
});

function show(invitations: SchemaOpenInvitation[], answerable = true) {
  const api = mockApi({ "/org/calendar-answer": () => eventStream([]) });
  const cards = normalise({ ...(FIXTURES.nothing as Parameters<typeof normalise>[0]), invitations, answerable });
  const view = render(
    <QueryClientProvider client={new QueryClient()}>
      <InvitationsCard cards={cards} />
    </QueryClientProvider>,
  );
  const answers = () => api.calls.filter((call) => call.url.includes("calendar-answer"));
  return { ...view, answers };
}

beforeEach(() => {
  sessionStorage.setItem("hz.token", "test");
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const later = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

it("shows one, who asks and what the day looks like, and the rest on a click", () => {
  const overlap = { kind: "overlaps", title: "Roadmap sync", start: NOW + 7200, end: NOW + 9000 } as const;
  show([invite("Supplier review", { day: overlap }), invite("Budget round")]);
  const card = screen.getByRole("region", { name: "2 invitations, 1 with an overlap" });
  expect(within(card).getByText(/^Overlaps Roadmap sync/)).toBeInTheDocument();
  expect(within(card).getByText("Ada Example asks")).toBeInTheDocument();
  expect(within(card).queryByText("Budget round")).not.toBeInTheDocument();
  fireEvent.click(within(card).getByRole("button", { name: "Show 1 more" }));
  expect(within(card).getByText("Budget round")).toBeInTheDocument();
});

it("sends an Accept after five seconds, not before", async () => {
  const { answers } = show([invite("Supplier review")]);
  fireEvent.click(screen.getByRole("button", { name: "Accept" }));
  await later(UNDO_MS - 100);
  expect(answers()).toHaveLength(0);
  await later(200);
  expect(answers()).toHaveLength(1);
});

it("sends nothing after an Undo", async () => {
  const { answers } = show([invite("Supplier review")]);
  fireEvent.click(screen.getByRole("button", { name: "Maybe" }));
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  await later(UNDO_MS * 2);
  expect(answers()).toHaveLength(0);
  expect(screen.getByRole("button", { name: "Accept" })).toBeEnabled();
});

it("does not lose the click when the calendar closes before that", async () => {
  const { answers, unmount } = show([invite("Supplier review")]);
  fireEvent.click(screen.getByRole("button", { name: "Accept" }));
  unmount();
  await later(0);
  expect(answers()).toHaveLength(1);
});

it("shows what a Decline sends before it goes out", async () => {
  const { answers } = show([invite("Supplier review")]);
  fireEvent.click(screen.getByRole("button", { name: "Decline…" }));
  await later(UNDO_MS * 2);
  expect(answers()).toHaveLength(0);
  expect(screen.getByText(/Your calendar answers “declined”/)).toBeInTheDocument();
});

it("says that an answer is for this date, with the series in the calendar, and names no private one", async () => {
  vi.useRealTimers();
  const { container } = show([invite(null, { repeats: true, was: NOW + 3600, kind: "changed" })]);
  expect(screen.getByText("Private invitation")).toBeInTheDocument();
  expect(screen.getByText("One date of a series: your answer is for this date.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /^Whole series in/ })).toBeInTheDocument();
  expect(screen.getByText(/^Moved from/)).toBeInTheDocument();
  await expectAccessible(container);
});

it("offers no answer where the calendar takes none, and nothing when none is open", () => {
  const { container, unmount } = show([invite("Supplier review")], false);
  expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  unmount();
  expect(container).toBeEmptyDOMElement();
  expect(show([]).container).toBeEmptyDOMElement();
});

it("marks one that starts within half an hour, and one that has begun", () => {
  const { unmount } = show([invite("Supplier review", { start: NOW + 720 })]);
  expect(screen.getByText(/12 min/, { selector: ".text-warn" })).toBeInTheDocument();
  unmount();
  show([invite("Supplier review", { start: NOW - 60 })]);
  expect(screen.getByText("It has started.")).toBeInTheDocument();
});

it("marks none that is further away", () => {
  const { container } = show([invite("Supplier review")]);
  expect(container.querySelector(".text-warn")).toBeNull();
});

it("says focus time and time off, not free", () => {
  show([invite("Supplier review", { day: { kind: "focus", title: "Mine", start: NOW + 7200, end: NOW + 9000 } })]);
  expect(screen.getByText(/^In your focus time,/)).toBeInTheDocument();
  expect(screen.queryByText("You are free then.")).not.toBeInTheDocument();
});

it("answers for the time that stood there at the click, and keeps the Decline open when it did not go out", async () => {
  const api = mockApi({ "/api/stream/org/calendar-answer": () => new Response("no", { status: 500 }) });
  const cards = (start: number) =>
    normalise({
      ...(FIXTURES.nothing as Parameters<typeof normalise>[0]),
      invitations: [invite("Supplier review", { start, end: start + 1800 })],
      answerable: true,
    });
  const card = (start: number) => (
    <QueryClientProvider client={new QueryClient()}>
      <InvitationsCard cards={cards(start)} />
    </QueryClientProvider>
  );
  const sent = async () =>
    Promise.all(api.calls.filter((c) => c.url.includes("calendar-answer")).map((c) => c.clone().json()));
  const { rerender } = render(card(NOW + 7200));
  fireEvent.click(screen.getByRole("button", { name: "Accept" }));
  rerender(card(NOW + 9000));
  await later(UNDO_MS + 100);
  expect(await sent()).toMatchObject([{ response: "accepted", start: NOW + 7200, end: NOW + 9000 }]);
  fireEvent.click(screen.getByRole("button", { name: "Decline…" }));
  fireEvent.click(screen.getByRole("button", { name: "Decline" }));
  await later(100);
  expect(await sent()).toHaveLength(2);
  expect(screen.getByText(/Your calendar answers “declined”/)).toBeInTheDocument();
});
