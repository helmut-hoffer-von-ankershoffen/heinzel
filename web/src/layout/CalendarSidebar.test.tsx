// The app's calendar sidebar with the shared meeting cards (design v3, section 7); the older sidebar behaviour (chooser,
// reminders, week list) is in CalendarPanel.test.tsx.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { FIXTURES } from "@/calendar/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { CalendarPanel } from "./CalendarPanel";

const week = {
  timezone: "UTC",
  since: "2026-12-06T23:00:00Z",
  until: "2026-12-13T23:00:00Z",
  events: [],
  problem: null,
  fix: null,
  calendars: [
    { id: "a", title: "A", primary: true },
    { id: "b", title: "B", primary: false },
  ],
  adapter: "fake",
  excluded: [],
};
const widget = {
  id: "clock:zones",
  module: "clock",
  plugin: "heinzel-clock",
  order: 300,
  refresh: 300,
  problem: null,
  menu_bar: "medium",
  title: "World clock",
  slots: { today: false },
  widget: { kind: "list", title: "World clock", items: [{ text: "Berlin", tone: "ok" }] },
};

function sidebar(name: string, extra: Record<string, unknown> = {}) {
  const cards = FIXTURES[name];
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(cards?.now as string));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const api = mockApi({
    "/api/org/meetings": cards,
    "/api/org/calendar": week,
    "/api/org/calendar-reminders-status": { enabled: true, service: "running", owner: "daemon" },
    "/api/system/ui/widgets": [widget],
    ...extra,
  });
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <CalendarPanel onClose={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...api, ...view, client };
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.setItem("hz.token", "test");
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("draws the shared cards, the countdown strip above them, and its Mute and Skip switches", async () => {
  const { container } = sidebar("now-late-then-back-to-back");
  expect(await screen.findByRole("region", { name: /you are late/ })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Then \u00b7 right after this" })).toBeInTheDocument();
  expect(screen.getByText(/^Planning (starts|ends) in|^Planning started/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Mute" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Skip this one" })).toBeInTheDocument();
  await expectAccessible(container);
});

it("repeats Join and the offered actions in the phone's bottom bar", async () => {
  const { container } = sidebar("now-late-then-back-to-back");
  await screen.findByRole("region", { name: /you are late/ });
  const bar = container.querySelector("[data-phone-bar]") as HTMLElement;
  expect(within(bar).getByRole("button", { name: /^Join/ })).toBeInTheDocument();
  expect(within(bar).getByRole("button", { name: "Running late\u2026" })).toBeInTheDocument();
});

it("names the meeting on a Join that stands away from its card", async () => {
  const { container } = sidebar("now-overlap");
  await screen.findByRole("region", { name: /^Now/ });
  const bar = container.querySelector("[data-phone-bar]") as HTMLElement;
  expect(within(bar).getByRole("button", { name: "Join: Quarterly planning" })).toBeInTheDocument();
});

it("has no bottom bar when there is nothing to join or do", async () => {
  const { container } = sidebar("nothing");
  await screen.findByText("Nothing until the end of tomorrow.");
  expect(container.querySelector("[data-phone-bar]")).toBeNull();
});

it("shows the plugins' At a glance group, folds it, and remembers the fold", async () => {
  const user = userEvent.setup();
  sidebar("next");
  const group = await screen.findByRole("region", { name: "At a glance" });
  expect(await within(group).findByRole("region", { name: "World clock" })).toBeInTheDocument();
  await user.click(within(group).getByRole("button", { name: "At a glance" }));
  expect(within(group).queryByRole("region", { name: "World clock" })).not.toBeInTheDocument();
  expect(localStorage.getItem("hz.calendar.glance")).toBe("closed");
});

it("pages weeks only in Week, and keeps the choice", async () => {
  const user = userEvent.setup();
  sidebar("next");
  await screen.findByRole("radio", { name: "Today" });
  expect(screen.queryByRole("button", { name: "Next week" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("radio", { name: "Week" }));
  expect(await screen.findByRole("button", { name: "Next week" })).toBeInTheDocument();
});

it("keeps the last cards offline, says since when, and turns the countdown buttons and the chooser off", async () => {
  let down = false;
  const cards = FIXTURES["now-late-then-back-to-back"];
  const { client } = sidebar("now-late-then-back-to-back", {
    "/api/org/meetings": () => (down ? new Response("down", { status: 503 }) : cards),
  });
  expect((await screen.findAllByRole("button", { name: "Running late\u2026" })).length).toBeGreaterThan(0);
  down = true;
  await act(async () => {
    await client.refetchQueries({ queryKey: ["org", "meetings"] });
  });
  expect(await screen.findByText(/^Offline \u00b7 as of \d\d:\d\d$/)).toBeInTheDocument();
  expect(screen.getByRole("region", { name: /you are late/ })).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole("button", { name: "Running late\u2026" })).not.toBeInTheDocument());
  await userEvent.setup().click(screen.getByRole("button", { name: /calendars$/ }));
  for (const box of screen.getAllByRole("checkbox")) expect(box).toBeDisabled();
});
