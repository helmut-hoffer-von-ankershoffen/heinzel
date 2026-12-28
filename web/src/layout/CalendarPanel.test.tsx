import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { onMenuAction } from "@/about/menu";
import * as browser from "@/lib/browser";
import { shell } from "@/test/fixtures";
import { stubMediaMatches } from "@/test/mediaQuery";
import { eventStream, expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { CalendarFooterBody, CalendarPaneBody, useCalendarPane } from "./CalendarPane";
import { CalendarPanel } from "./CalendarPanel";

// The week list is the long form of these tests; Today is the default and has its own test below.
beforeEach(() => localStorage.setItem("hz.calendar.view", "week"));

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

function panel(local: boolean, service = "not installed", owner: string | null = null, unit: string | null = null) {
  vi.spyOn(browser, "isLocalServer").mockReturnValue(local);
  const requests = mockApi({
    "/api/org/calendar": {
      timezone: "Europe/Berlin",
      since: "2026-11-02T00:00:00Z",
      until: "2026-11-09T00:00:00Z",
      events: [],
      problem: null,
      fix: null,
    },
    "/api/org/calendar-reminders-status": { enabled: true, service, owner, unit },
    "/api/stream/system/daemon/install": () => eventStream([], { message: "installed" }),
    "/api/stream/system/daemon/resume": () => eventStream([], { paused: false }),
  });
  const rendered = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <CalendarPanel onClose={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...requests, ...rendered };
}

it("turns on the background service for reminders only after explicit confirmation", async () => {
  const { calls, container } = panel(true);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Turn on background service" }));
  expect(screen.getByRole("dialog")).toHaveTextContent("Starts at sign-in");
  expect(container.textContent).not.toContain("hz org");
  expect(calls.filter((call) => call.method === "POST")).toHaveLength(0);
  await expectAccessible(container);
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  expect(calls.filter((call) => call.method === "POST")).toHaveLength(0);
  await user.click(screen.getByRole("button", { name: "Turn on background service" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Install background service" }));
  await waitFor(() => expect(calls.filter((call) => call.method === "POST")).toHaveLength(1));
  const request = calls.find((call) => call.method === "POST");
  expect(new URL(request?.url ?? "").pathname).toBe("/api/stream/system/daemon/install");
  expect(calls.some((call) => new URL(call.url).pathname.includes("calendar-reminders-install"))).toBe(false);
});

it("resumes a paused background service as the one reminder action", async () => {
  const { calls } = panel(true, "paused", "daemon");
  const user = userEvent.setup();
  expect(await screen.findByText("The background service is paused, so meeting reminders wait.")).toBeInTheDocument();
  const row = screen.getByRole("group", { name: "Actions" });
  const resume = within(row).getByRole("button", { name: "Resume background service" });
  expect(row.querySelector("button, a")).toBe(resume);
  await user.click(resume);
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: /Resume/ }));
  await waitFor(() => expect(calls.filter((call) => call.method === "POST")).toHaveLength(1));
  expect(new URL(calls.find((call) => call.method === "POST")?.url ?? "").pathname).toBe(
    "/api/stream/system/daemon/resume",
  );
});

it("names a reminder service changed outside Heinzel and leads to Doctor, with the path only locally", async () => {
  const unit = "~/Library/LaunchAgents/io.github.example.calendar-reminders.abc.plist";
  panel(true, "changed", null, unit);
  expect(await screen.findByText(`Reminder service was changed outside Heinzel. ${unit}`)).toBeInTheDocument();
  const row = screen.getByRole("group", { name: "Actions" });
  const doctor = within(row).getByRole("link", { name: "Open Doctor" });
  expect(row.querySelector("button, a")).toBe(doctor);
  expect(doctor).toHaveAttribute("href", "/doctor");
  expect(screen.queryByRole("button", { name: "Turn on background service" })).not.toBeInTheDocument();
});

it("shows a remote browser the changed reminder service without its path", async () => {
  panel(false, "unverified", null, "~/Library/LaunchAgents/x.plist");
  expect(await screen.findByText("Reminder service was changed outside Heinzel.")).toBeInTheDocument();
  expect(screen.queryByText(/LaunchAgents/)).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Open Doctor" })).not.toBeInTheDocument();
});

it("does not offer server persistence setup from a remote browser", async () => {
  const { calls } = panel(false);
  expect(await screen.findByText(/Open Calendar on this computer/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Turn on background service" })).not.toBeInTheDocument();
  expect(calls.filter((call) => call.method === "POST")).toHaveLength(0);
});

const baseEvent = { id: "one", start: "2026-11-07T08:00:00Z", end: "2026-11-07T08:45:00Z", all_day: false };
const weekOf = (events: object[]) => ({
  timezone: "Europe/Berlin",
  since: "2026-11-02T00:00:00Z",
  until: "2026-11-09T00:00:00Z",
  events,
  problem: null,
  fix: null,
});

function CalendarSettingsLocation() {
  return (
    <span hidden data-testid="calendar-settings-location">
      {useLocation().search}
    </span>
  );
}

const NOTE = "Only your main calendar is read so far. An update may bring the others.";

it.each([
  { inventory: null, note: null, status: "Calendar choices unavailable." },
  // k5azd: the server says that only one calendar is read; the way to the others is a button beside it.
  { inventory: null, note: NOTE, status: NOTE },
  { inventory: [], note: null, status: "No readable calendars." },
])("keeps Calendar settings visible without choices ($status)", async ({ inventory, note, status }) => {
  mockApi({
    "/api/org/calendar": {
      ...weekOf(inventory === null ? [{ ...baseEvent, title: "Existing meeting" }] : []),
      calendars: inventory,
      adapter: "fixture",
      sources_note: note,
    },
    "/api/org/calendar-reminders-status": { enabled: false, service: "not installed" },
  });
  const onClose = vi.fn();
  const { container } = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <CalendarPanel onClose={onClose} />
        <CalendarSettingsLocation />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText(status)).toBeInTheDocument();
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  if (inventory === null) expect(screen.getByRole("button", { name: /Existing meeting/ })).toBeInTheDocument();
  const settings = screen.getByRole("button", { name: "Calendar settings" });
  await expectAccessible(container);
  const updates = vi.fn();
  const stop = onMenuAction(["updates"], updates);
  for (const button of screen.queryAllByRole("button", { name: "Check for updates" })) await userEvent.click(button);
  stop();
  expect(updates).toHaveBeenCalledTimes(note ? 1 : 0);
  await userEvent.setup().click(settings);
  expect(onClose).toHaveBeenCalledOnce();
  expect(screen.getByTestId("calendar-settings-location")).toHaveTextContent("?settings=connectors");
});

it.each([true, false])(
  "says once that there is no calendar, with one button to connect it (local: %s)",
  async (local) => {
    vi.spyOn(browser, "isLocalServer").mockReturnValue(local);
    mockApi({
      "/api/org/calendar": { ...weekOf([]), problem: "No calendar connected.", fix: "fixture-link" },
      "/api/org/calendar-reminders-status": { enabled: false, service: "not installed" },
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <CalendarPanel onClose={vi.fn()} />
          <CalendarSettingsLocation />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const said = await screen.findByText("No calendar connected.");
    const panel = screen.getByRole("region", { name: "Calendar" });
    await waitFor(() => expect(panel).toHaveTextContent(/^Calendar\s*No calendar connected\.\s*Connect a calendar…$/));
    const buttons = within(panel).getAllByRole("button");
    expect(buttons.map((button) => button.textContent || button.getAttribute("aria-label"))).toEqual([
      "Close calendar",
      "Connect a calendar…",
    ]);
    expect(within(panel).queryByRole("link")).not.toBeInTheDocument();
    // In the panel's one row, which follows the sentence instead of standing at the far end of the panel.
    expect(buttons[1]?.closest("[data-pane-actions]")).not.toBeNull();
    expect(said.closest("[data-calendar-scroll]")).not.toHaveClass("flex-1");
    await userEvent.setup().click(screen.getByRole("button", { name: /Connect a calendar/ }));
    expect(screen.getByTestId("calendar-settings-location")).toHaveTextContent("?settings=connectors");
  },
);

function renderIn(node: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
}

function FooterPane() {
  return <CalendarFooterBody pane={useCalendarPane(Date.now())} now={Date.now()} />;
}

const RAW =
  "gws is not signed in to Google (invalid_grant: Token has been expired or revoked.). Sign in again: hz setup google.";

it("says an expired sign-in once: one message, one command, the raw error once, nothing else about choices or reminders", async () => {
  vi.spyOn(browser, "isLocalServer").mockReturnValue(false);
  mockApi({
    "/api/org/calendar": { ...weekOf([]), problem: RAW },
    "/api/org/agenda": { current: null, next: null, problem: RAW },
    "/api/org/calendar-reminders-status": { enabled: false, service: "not installed" },
    "/api/system/connector/list": { connectors: [] },
  });
  renderIn(<CalendarPanel onClose={vi.fn()} />);
  expect(await screen.findByText(/Google sign-in expired\. On the computer that runs Heinzel, run:/)).toBeVisible();
  expect(screen.getAllByText("hz setup google")).toHaveLength(1);
  expect(screen.getAllByText(/invalid_grant/)).toHaveLength(1);
  expect(screen.queryByText(/choices unavailable/)).not.toBeInTheDocument();
  expect(screen.queryByText(/reminders are off/i)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Calendar settings|Connect/ })).not.toBeInTheDocument();
});

it("keeps the footer pane to one short line for an expired sign-in, so the popover repeats nothing", async () => {
  mockApi({
    "/api/org/agenda": { current: null, next: null, problem: RAW },
    "/api/system/connector/list": { connectors: [] },
  });
  renderIn(<FooterPane />);
  expect(await screen.findByText("Sign-in expired. Open the calendar for the fix.")).toBeVisible();
  expect(screen.queryByText(/invalid_grant|hz setup/)).not.toBeInTheDocument();
});

it("tells my answer to each meeting in the footer pane while the calendar is offline, and lists none I declined", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const now = Date.now();
  const entry = (title: string, from: number, response: string) => ({
    ...baseEvent,
    id: title,
    title,
    start: new Date(now + from * 60_000).toISOString(),
    end: new Date(now + (from + 20) * 60_000).toISOString(),
    response,
  });
  const next = entry("Planning", 40, "accepted");
  const asked = entry("Supplier review", 30, "pending");
  const later = [entry("No thanks", 60, "declined"), entry("Perhaps", 90, "tentative"), entry("Open", 120, "pending")];
  let up = true;
  const down = () => new Response("busy", { status: 503 });
  mockApi({
    "/api/org/agenda": () => (up ? { current: null, next, asked, unanswered: 2, problem: null } : down()),
    "/api/org/calendar": () => (up ? weekOf([asked, next, ...later]) : down()),
  });
  renderIn(
    <>
      <Footer />
      <FooterPane />
    </>,
  );
  await screen.findByRole("region", { name: "Then" });
  up = false;
  await act(() => vi.advanceTimersByTimeAsync(61_000)); // the agenda is read once a minute
  // Offline the footer pane is the same summary: both say it.
  await waitFor(() => expect(screen.getAllByRole("region", { name: "Then" })).toHaveLength(2));
  expect(screen.getAllByText(/^Offline · as of/)).toHaveLength(2);
  for (const then of screen.getAllByRole("region", { name: "Then" })) {
    expect(within(then).getAllByRole("listitem")).toHaveLength(2);
    expect(then).toHaveTextContent(/Perhaps .*Maybe.*Open Not answered$/);
  }
  for (const own of screen.getAllByRole("region", { name: "Your answer" }))
    expect(own).toHaveTextContent(/Supplier review Not answered.*2 not answered$/);
  expect(screen.queryByText(/No thanks/)).not.toBeInTheDocument();
});

const personal = { id: "personal", title: "Personal", primary: true };
const family = { id: "family", title: "Family", primary: false };

/** A server that keeps the one calendar choice: the week, the agenda and the choice operation all follow it. */
function serverWithChoice(start: string[] = []) {
  const state = { excluded: start };
  const entries = [
    { ...baseEvent, id: "p", calendar_id: "personal", title: "Personal meeting" },
    { ...baseEvent, id: "f", calendar_id: "family", title: "Family meeting" },
  ];
  const chosen = () => entries.filter((event) => !state.excluded.includes(event.calendar_id));
  const api = mockApi({
    "/api/org/calendar": () => ({
      ...weekOf(chosen()),
      calendars: [personal, family],
      adapter: "google",
      excluded: state.excluded,
    }),
    "/api/org/agenda": () => {
      const first = chosen()[0];
      const soon = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString();
      return {
        current: null,
        next: first ? { id: first.id, title: first.title, start: soon(30), end: soon(60) } : null,
        problem: null,
        timezone: "Europe/Berlin",
      };
    },
    "/api/stream/org/calendar-choose": async (request: Request) => {
      const body = (await request.clone().json()) as { adapter: string; excluded: string[] };
      state.excluded = body.excluded;
      return eventStream([], body);
    },
    "/api/org/calendar-reminders-status": { enabled: false, service: "not installed" },
  });
  return { ...api, state };
}

it("shows every calendar by default and keeps a calendar switched off on the server", async () => {
  const { calls, state } = serverWithChoice();
  const user = userEvent.setup();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <CalendarPanel onClose={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await user.click(await screen.findByRole("button", { name: /^(All \d+|\d+ of \d+) calendars$/ }));
  expect(await screen.findByRole("checkbox", { name: "Personal (primary)" })).toBeChecked();
  expect(await screen.findByRole("checkbox", { name: "Family" })).toBeChecked();
  expect(await screen.findByRole("button", { name: /Family meeting/ })).toBeInTheDocument();
  await expectAccessible(view.container);
  await user.click(screen.getByRole("checkbox", { name: "Family" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: /Family meeting/ })).not.toBeInTheDocument());
  expect(screen.getByRole("button", { name: /Personal meeting/ })).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: "Family" })).not.toBeChecked();
  expect(state.excluded).toEqual(["family"]);
  const choose = calls.filter((call) => new URL(call.url).pathname === "/api/stream/org/calendar-choose").at(-1);
  expect(choose?.method).toBe("POST");
  expect(new URL(choose?.url ?? "").search).toBe("");
  expect(await choose?.json()).toEqual({ adapter: "google", excluded: ["family"] });
  expect(localStorage.getItem("hz.calendar.adapter")).toBeNull();
  view.unmount();
  // Another browser or device reads the same choice: nothing is kept in this one.
  localStorage.clear();
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <CalendarPanel onClose={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await user.click(await screen.findByRole("button", { name: /^(All \d+|\d+ of \d+) calendars$/ }));
  expect(await screen.findByRole("checkbox", { name: "Family" })).not.toBeChecked();
});

function Footer() {
  const pane = useCalendarPane(Date.now());
  return <CalendarPaneBody pane={pane} now={Date.now()} />;
}

it("makes the footer pane and the sidebar read the same selection", async () => {
  const { state } = serverWithChoice();
  const user = userEvent.setup();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <CalendarPanel onClose={vi.fn()} />
        <Footer />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const next = () => screen.getByRole("region", { name: "Next" });
  await waitFor(() => expect(next()).toHaveTextContent("Next: Personal meeting"));
  await user.click(await screen.findByRole("button", { name: /^(All \d+|\d+ of \d+) calendars$/ }));
  await user.click(await screen.findByRole("checkbox", { name: "Personal (primary)" }));
  await waitFor(() => expect(state.excluded).toEqual(["personal"]));
  await waitFor(() => expect(next()).toHaveTextContent("Next: Family meeting"));
  expect(next()).not.toHaveTextContent("Personal meeting");
});

it("keeps the picker and other meetings available when one calendar fails", async () => {
  mockApi({
    "/api/org/calendar": {
      ...weekOf([{ ...baseEvent, calendar_id: "personal", title: "Personal meeting" }]),
      adapter: "google",
      calendars: [personal, family],
      excluded: [],
      warnings: ["Family: Access expired"],
    },
    "/api/org/calendar-reminders-status": { enabled: false, service: "not installed" },
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <CalendarPanel onClose={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await waitFor(() => expect(screen.getByText("Family: Access expired")).toBeInTheDocument());
  expect(await screen.findByRole("button", { name: /Personal meeting/ })).toBeInTheDocument();
  await userEvent.setup().click(await screen.findByRole("button", { name: /^(All \d+|\d+ of \d+) calendars$/ }));
  expect(await screen.findByRole("checkbox", { name: "Family" })).toBeChecked();
});

it("never says that there are no events when a calendar could not be read", async () => {
  mockApi({
    "/api/org/calendar": {
      ...weekOf([]),
      adapter: "google",
      calendars: [personal, family],
      excluded: [],
      warnings: ["Family: Access expired"],
    },
    "/api/org/calendar-reminders-status": { enabled: false, service: "not installed" },
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <CalendarPanel onClose={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect((await screen.findAllByText("No events in the calendars that could be read")).length).toBeGreaterThan(0);
  expect(screen.queryByText("No events today")).not.toBeInTheDocument();
});

it("Refresh aborts the older calendar read, so a stale response never overwrites the edited meeting", async () => {
  let finishOld = () => {};
  const first = new Promise((resolve) => {
    finishOld = () => resolve(weekOf([{ ...baseEvent, title: "Old title" }]));
  });
  const calendar = vi
    .fn()
    .mockReturnValueOnce(first)
    .mockReturnValue(weekOf([{ ...baseEvent, title: "Edited title" }]));
  const { calls } = mockApi({ ...shell, "/api/org/calendar": calendar });
  const user = userEvent.setup();
  renderAt("/");
  await user.click(await screen.findByRole("button", { name: "Open calendar" }));
  await waitFor(() => expect(calendar).toHaveBeenCalledTimes(1));
  await user.click(screen.getByRole("button", { name: "Refresh" }));
  expect(await screen.findByText("Edited title")).toBeInTheDocument();
  finishOld();
  const reads = calls.filter((request) => new URL(request.url).pathname === "/api/org/calendar");
  expect(reads).toHaveLength(2);
  expect(reads[0]?.signal.aborted).toBe(true);
  expect(reads[1]?.cache).toBe("no-store");
  expect(screen.queryByText("Old title")).not.toBeInTheDocument();
});

it("opens a clicked meeting's details with provider, Join, organizer and guests, and closes back to its row", async () => {
  vi.spyOn(browser, "isLocalServer").mockReturnValue(true);
  mockApi({
    "/api/org/calendar": weekOf([
      {
        ...baseEvent,
        title: "Weekly sync",
        conference_url: "https://acme.zoom.us/j/123",
        organizer: { name: "Ada Lovelace", email: "ada@example.com" },
        attendees: [
          { name: "Ada Lovelace", email: "ada@example.com", response: "accepted" },
          { email: "bob@example.com", response: "pending" },
          { name: "Ada Lovelace", email: "ada@example.com", response: "accepted" },
        ],
        response: "tentative",
        description: "Agenda: numbers",
      },
      { ...baseEvent, id: "two", title: "Plain" },
    ]),
    "/api/org/calendar-reminders-status": { enabled: false, service: "not installed" },
  });
  const user = userEvent.setup();
  const { container } = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <CalendarPanel onClose={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByRole("button", { name: /Plain/ })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Join Zoom meeting" })).toHaveAttribute("href", "https://acme.zoom.us/j/123");
  const row = screen.getByRole("button", { name: /Weekly sync/ });
  await user.click(row);
  const sheet = await screen.findByRole("dialog", { name: "Weekly sync" });
  expect(within(sheet).getByRole("button", { name: "Join Zoom" })).toBeInTheDocument();
  expect(sheet).toHaveTextContent("OrganizerAda Lovelace");
  expect(within(sheet).getByRole("heading", { name: "Accepted (1)" })).toBeInTheDocument();
  expect(within(sheet).getByRole("heading", { name: "No answer yet (1)" })).toBeInTheDocument();
  expect(sheet).toHaveTextContent("bob@example.com");
  expect(sheet).toHaveTextContent("Your answerMaybe");
  expect(within(sheet).getByRole("region", { name: "Agenda" })).toHaveTextContent("Agenda: numbers");
  expect(row).toHaveAttribute("aria-pressed", "true");
  await expectAccessible(container);
  await user.click(within(sheet).getByRole("button", { name: "Close details" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await waitFor(() => expect(row).toHaveFocus());
});

it("leads the bottom row with Turn on background service, in words, while this computer has no reminders", async () => {
  panel(true);
  const row = (await screen.findByRole("group", { name: "Actions" })) as HTMLElement;
  const turnOn = await within(row).findByRole("button", { name: "Turn on background service" });
  expect(row.querySelector("button, a")).toBe(turnOn);
  expect(turnOn).toHaveTextContent("Turn on background service");
  expect(screen.queryByText(/background worker/)).not.toBeInTheDocument();
});

it("puts Close in the title row and the reminder actions in one bottom row", async () => {
  panel(true, "running", "worker");
  const close = await screen.findByRole("button", { name: "Close calendar" });
  expect(close.closest("[data-pane-chrome]")).not.toBeNull();
  expect(close).toHaveTextContent("");
  const row = (await screen.findByRole("group", { name: "Actions" })) as HTMLElement;
  const buttons = [...row.querySelectorAll<HTMLElement>("button, a")];
  expect(buttons.map((button) => button.getAttribute("aria-label") ?? button.textContent)).toEqual([
    "Turn off reminders on this computer",
  ]);
});

it("opens on Today and keeps the choice of Week", async () => {
  localStorage.clear();
  panel(true);
  const user = userEvent.setup();
  const today = await screen.findByRole("radio", { name: "Today" });
  expect(today).toBeChecked();
  expect(screen.queryByRole("button", { name: "Next week" })).not.toBeInTheDocument();
  await user.click(screen.getByRole("radio", { name: "Week" }));
  expect(await screen.findByRole("button", { name: "Next week" })).toBeInTheDocument();
  expect(localStorage.getItem("hz.calendar.view")).toBe("week");
});

// The agenda, with the clock fixed to Sun 2026-11-08 08:18 in Europe/Berlin (07:18Z) and the API zone Europe/Berlin.
const NOW = "2026-11-08T07:18:00Z";
const meeting = (id: string, title: string, start: string, end: string, extra: object = {}) => ({
  id,
  title,
  start,
  end,
  all_day: false,
  ...extra,
});
const agendaEvents = [
  meeting("offsite", "Offsite", "2026-11-06T17:00:00Z", "2026-11-07T09:00:00Z"),
  meeting("sat", "Test2", "2026-11-07T08:00:00Z", "2026-11-07T08:45:00Z"),
  meeting("market", "Woltersdorf market", "2026-11-07T23:00:00Z", "2026-11-08T23:00:00Z", { all_day: true }),
  meeting("standup", "Standup", "2026-11-08T07:00:00Z", "2026-11-08T07:30:00Z"),
  meeting("review", "Review with Anna", "2026-11-08T09:00:00Z", "2026-11-08T09:45:00Z", {
    conference_url: "https://acme.zoom.us/j/9",
  }),
  meeting("dentist", "Dentist", "2026-11-08T13:00:00Z", "2026-11-08T14:00:00Z"),
];
const nextWeek = {
  timezone: "Europe/Berlin",
  since: "2026-11-08T23:00:00Z",
  until: "2026-11-15T23:00:00Z",
  events: [meeting("plan", "Planning", "2026-11-09T09:00:00Z", "2026-11-09T10:00:00Z")],
  problem: null,
  fix: null,
};
const thisWeek = (events: object[], timezone = "Europe/Berlin") => ({
  timezone,
  since: "2026-11-01T23:00:00Z",
  until: "2026-11-08T23:00:00Z",
  events,
  problem: null,
  fix: null,
});

function agenda(
  events: object[] = agendaEvents,
  { local = true, service = "not installed", enabled = true, owner = null as string | null } = {},
) {
  vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
  vi.setSystemTime(new Date(NOW));
  vi.spyOn(browser, "isLocalServer").mockReturnValue(local);
  const scroll = vi.fn();
  Object.defineProperty(Element.prototype, "scrollTo", { value: scroll, configurable: true, writable: true });
  mockApi({
    "/api/org/calendar": (request: Request) =>
      new URL(request.url).searchParams.get("offset") === "1" ? nextWeek : thisWeek(events),
    "/api/org/calendar-reminders-status": { enabled, service, owner },
  });
  const view = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <CalendarPanel onClose={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { scroll, ...view };
}
afterEach(() => Reflect.deleteProperty(Element.prototype, "scrollTo"));

const headers = () => screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
const listed = (section: HTMLElement) =>
  within(section)
    .queryAllByRole("button")
    .map((b) => b.getAttribute("aria-label"));

it("names each day in a sticky header, Today first among the live ones, and drops empty days", async () => {
  agenda();
  await screen.findByText("Standup");
  expect(headers()).toEqual(["Fri 6 Nov", "Yesterday \u00b7 Sat 7 Nov", "Today \u00b7 Sun 8 Nov"]);
  for (const heading of screen.getAllByRole("heading", { level: 3 }))
    expect(heading.parentElement).toHaveClass("sticky", "top-0", "bg-background");
  expect(screen.getByRole("list", { name: "Agenda" })).toBeInTheDocument();
});

it("keeps Today with a quiet sentence when it has no events, and captions another week instead", async () => {
  agenda([agendaEvents[1] ?? {}]);
  expect(await screen.findByText("No events today")).toBeInTheDocument();
  expect(headers()).toEqual(["Yesterday \u00b7 Sat 7 Nov", "Today \u00b7 Sun 8 Nov"]);
  expect(screen.queryByText(/2\u20138 Nov/)).not.toBeInTheDocument();
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Next week" }));
  expect(await screen.findByText("9\u201315 Nov 2026")).toBeInTheDocument();
  expect(headers()).toEqual(["Tomorrow \u00b7 Mon 9 Nov"]);
  expect(screen.queryByText("No events today")).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { current: "date" })).not.toBeInTheDocument();
});

it("shows times only in rows: the date is said once, in the header", async () => {
  const { container } = agenda();
  await screen.findByText("Standup");
  const rows = [...container.querySelectorAll("ul > li")];
  expect(rows).toHaveLength(7);
  for (const row of rows) {
    const text = (row.querySelector("button > span") as HTMLElement).textContent ?? "";
    expect(text).toMatch(/^(\d{2}:\d{2}|All day|\u2192 \d{2}:\d{2})/);
    expect(row.textContent).not.toMatch(/\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b|20\d\d/);
  }
  const month = /Nov/g;
  const inHeaders = headers().join(" ").match(month)?.length;
  expect(inHeaders).toBe(3);
  expect(container.textContent?.match(month)?.length).toBe(3);
});

it("shows a multi-day meeting under each day with arrows, and All day for whole days", async () => {
  agenda();
  await screen.findByText("Standup");
  const section = (name: RegExp) => screen.getByRole("heading", { name }).closest("section") as HTMLElement;
  expect(within(section(/Fri 6 Nov/)).getByRole("button", { name: /18:00.*Offsite/ })).toHaveTextContent(
    "18:00 \u2192",
  );
  const saturday = section(/Sat 7 Nov/);
  expect(within(saturday).getByRole("button", { name: /10:00.*Offsite/ })).toHaveTextContent("\u2192 10:00");
  expect(within(saturday).getByRole("button", { name: /09:00\s*09:45\s*Test2/ })).toHaveTextContent("09:0009:45");
  expect(within(section(/Today/)).getByRole("button", { name: /All day\s*Woltersdorf market/ })).toHaveTextContent(
    "All day",
  );
});

it("pins each day's all-day rows under its sticky header while the timed rows scroll beneath", async () => {
  agenda([
    ...agendaEvents,
    meeting("holiday", "Holiday", "2026-11-07T23:00:00Z", "2026-11-08T23:00:00Z", { all_day: true }),
  ]);
  await screen.findByText("Standup");
  const today = screen.getByRole("heading", { name: /Today/ });
  const pinned = today.parentElement as HTMLElement;
  expect(pinned).toHaveClass("sticky", "top-0", "z-10", "bg-background");
  // The sticky block lives inside the day's section, so it scrolls away with its day.
  expect(pinned.parentElement).toBe(today.closest("section"));
  // top-0 is the scroller's padding edge: any top padding there would leave a strip where scrolled rows show above it.
  const scroller = pinned.closest("[data-calendar-scroll]") as HTMLElement;
  expect(scroller.className).not.toMatch(/(^|\s)(p|py|pt)-/);
  expect(pinned).toHaveClass("shadow-[0_1px_0_0_var(--color-background)]");
  expect(within(pinned).getByRole("button", { name: /All day\s*Woltersdorf market/ })).toBeInTheDocument();
  expect(within(pinned).getByRole("button", { name: /All day\s*Holiday/ })).toBeInTheDocument();
  for (const name of [/Standup/, /Review with Anna/, /Dentist/])
    expect(within(pinned).queryByRole("button", { name })).not.toBeInTheDocument();
  // The now line still splits only the timed rows.
  const section = today.closest("section") as HTMLElement;
  const order = [...section.querySelectorAll("button, hr")].map((node) => node.textContent || node.tagName);
  expect(order.findIndex((text) => text === "HR")).toBeGreaterThan(order.findIndex((text) => /Standup/.test(text)));
  // A day without whole-day rows pins only its header.
  const saturday = screen.getByRole("heading", { name: /Sat 7 Nov/ }).parentElement as HTMLElement;
  expect(within(saturday).queryAllByRole("button")).toHaveLength(0);
});

it("marks the running meeting, the now line and the next meeting, and moves them with the clock", async () => {
  const { container } = agenda();
  const today = (await screen.findByRole("heading", { name: /Today/ })).closest("section") as HTMLElement;
  expect(today).toHaveAttribute("aria-current", "date");
  const standup = within(today).getByRole("button", { name: /08:00\s*08:30\s*Standup\s*Now\s*12 min left/ });
  expect(standup).toHaveTextContent("Now");
  expect(standup).toHaveTextContent("12 min left");
  expect(standup.closest("li")).toHaveClass("border-primary");
  expect(standup.querySelector("[data-progress]")).toHaveStyle({ width: "60%" });
  const separator = within(today).getByRole("separator", { name: "Now, 08:18" });
  expect(standup.compareDocumentPosition(separator) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const review = within(today).getByRole("button", { name: /Review with Anna/ });
  expect(review.compareDocumentPosition(separator) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
  expect(review).toHaveTextContent("in 1 h 42 min");
  const dentist = within(today).getByRole("button", { name: /Dentist/ });
  expect(dentist).not.toHaveTextContent(/in \d|Now|left/);
  expect(container.querySelectorAll("[data-progress]")).toHaveLength(1);

  act(() => vi.advanceTimersByTime(15 * 60_000));
  expect(within(today).getByRole("separator", { name: "Now, 08:33" })).toBeInTheDocument();
  expect(container.querySelector("[data-progress]")).toBeNull();
  expect(within(today).getByRole("button", { name: /Standup/ })).not.toHaveTextContent("Now");
  expect(
    within(today)
      .getByRole("button", { name: /Standup/ })
      .closest("li"),
  ).toHaveClass("text-muted-foreground");

  act(() => vi.advanceTimersByTime(105 * 60_000));
  const moved = within(today).getByRole("separator", { name: "Now, 10:18" });
  const reviewAgain = within(today).getByRole("button", { name: /Review with Anna/ });
  expect(reviewAgain.compareDocumentPosition(moved) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(within(today).getByRole("button", { name: /Dentist/ })).toHaveTextContent("in 3 h 42 min");
});

it("mutes past days and finished rows, and the header says the day so colour is never the only signal", async () => {
  agenda();
  await screen.findByText("Standup");
  const yesterday = screen.getByRole("heading", { name: /Yesterday/ }).closest("section") as HTMLElement;
  expect(yesterday).toHaveClass("text-muted-foreground");
  expect(yesterday).toHaveTextContent("Yesterday");
  const today = screen.getByRole("heading", { name: /Today/ }).closest("section") as HTMLElement;
  expect(today).not.toHaveClass("text-muted-foreground");
  expect(listed(today)).toHaveLength(4);
  act(() => vi.advanceTimersByTime(60 * 60_000));
  expect(
    within(today)
      .getByRole("button", { name: /Standup/ })
      .closest("li"),
  ).toHaveClass("text-muted-foreground");
  expect(
    within(today)
      .getByRole("button", { name: /Review/ })
      .closest("li"),
  ).not.toHaveClass("text-muted-foreground");
});

it("scrolls notices, events and actions together on a short screen, under the title", async () => {
  stubMediaMatches((query) => query === "(max-height: 480px)");
  agenda(agendaEvents, { enabled: false });
  const event = (await screen.findByText("Standup")) as HTMLElement;
  const area = event.closest("[data-calendar-scroll]") as HTMLElement;
  expect(document.querySelectorAll("[data-calendar-scroll]")).toHaveLength(1);
  expect(area).toHaveClass("overflow-y-auto", "min-h-0", "flex-1");
  expect(area.querySelector(".overflow-y-auto")).toBeNull(); // no second scroller inside it
  expect(area).toContainElement(await screen.findByRole("link", { name: "Notification settings" }));
  expect(area).not.toContainElement(screen.getByRole("button", { name: "Close calendar" }));
});

it("scrolls the whole panel as one while the keyboard is open, so that no action ends outside it", async () => {
  document.documentElement.dataset.keyboardOpen = "true";
  try {
    agenda(agendaEvents, { enabled: false });
    const event = (await screen.findByText("Standup")) as HTMLElement;
    const area = event.closest("[data-calendar-scroll]") as HTMLElement;
    expect(document.querySelectorAll("[data-calendar-scroll]")).toHaveLength(1);
    expect(area).toHaveClass("overflow-y-auto", "min-h-0", "flex-1");
    expect(area).toContainElement(await screen.findByRole("link", { name: "Notification settings" }));
  } finally {
    delete document.documentElement.dataset.keyboardOpen;
  }
});

it("keeps the field being typed in within sight while the keyboard is open", async () => {
  document.documentElement.dataset.keyboardOpen = "true";
  const scroll = vi.fn();
  const original = Element.prototype.scrollIntoView;
  Element.prototype.scrollIntoView = scroll;
  try {
    agenda(agendaEvents, { enabled: false });
    const area = (await screen.findByText("Standup")).closest("section[aria-label]") as HTMLElement;
    const field = document.createElement("input");
    area.append(field);
    scroll.mockClear();
    fireEvent.input(field, { target: { value: "Berlin" } });
    expect(scroll).toHaveBeenCalledWith({ block: "nearest" });
    expect(scroll.mock.contexts.at(-1)).toBe(field);
  } finally {
    Element.prototype.scrollIntoView = original;
    delete document.documentElement.dataset.keyboardOpen;
  }
});

it("pages weeks in the sidebar, and returns to this week and scrolls Today to the top", async () => {
  const { scroll } = agenda(agendaEvents, { service: "running" });
  await screen.findByText("Standup");
  expect(scroll).toHaveBeenCalledTimes(1);
  expect(scroll.mock.contexts[0]).toHaveAttribute("data-calendar-scroll");
  expect(scroll).toHaveBeenLastCalledWith(expect.objectContaining({ top: 0 }));
  const thisWeekButton = screen.getByRole("button", { name: "This week" });
  expect(thisWeekButton).toBeDisabled();
  for (const name of ["Previous week", "Next week"]) {
    const button = screen.getByRole("button", { name });
    expect(button).toHaveAttribute("title", name);
    expect(button).toHaveTextContent("");
  }
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Next week" }));
  await screen.findByText("Planning");
  const back = screen.getAllByRole("button").find((button) => /^\d/.test(button.textContent ?? "")) as HTMLElement;
  expect(back).toBeEnabled();
  await user.click(back);
  await screen.findByText("Standup");
  expect(scroll).toHaveBeenCalledTimes(2);
  expect(scroll.mock.contexts[1]).toHaveAttribute("data-calendar-scroll");
});

it("scrolls only the agenda by Today's offset within its viewport", async () => {
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    return { top: this.hasAttribute("aria-current") ? 180 : 60 } as DOMRect;
  });
  const { scroll } = agenda();
  await screen.findByText("Standup");
  expect(scroll).toHaveBeenCalledTimes(1);
  expect(scroll.mock.contexts[0]).toHaveAttribute("data-calendar-scroll");
  expect(scroll).toHaveBeenCalledWith(expect.objectContaining({ top: 120 }));
});

it("says the reminder state in one line with an icon and nothing to press", async () => {
  const { container } = agenda();
  const band = await screen.findByText("Meeting reminders need the background service on this computer.");
  expect(band.querySelector("svg")).not.toBeNull();
  expect(band.querySelector("a, button")).toBeNull();
  expect(band.closest("a, button")).toBeNull();
  expect(container.querySelectorAll("a")).toHaveLength(1); // only the review meeting
  expect(screen.getByRole("button", { name: "Turn on background service" })).toBeInTheDocument();
});

it("hides the band while the background service delivers reminders, with nothing to remove", async () => {
  agenda(agendaEvents, { service: "running", owner: "daemon" });
  await screen.findByText("Standup");
  expect(screen.queryByText(/Meeting reminders|Calendar reminders|state is unavailable/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Turn off reminders on this computer" })).not.toBeInTheDocument();
});

it("still offers removing the separate worker when no calendar is connected any more", async () => {
  mockApi({
    "/api/org/calendar": { ...weekOf([]), problem: "No calendar connected.", fix: "fixture-link" },
    "/api/org/calendar-reminders-status": { enabled: true, service: "running", owner: "worker" },
  });
  renderIn(<CalendarPanel onClose={vi.fn()} />);
  expect(await screen.findByRole("button", { name: "Turn off reminders on this computer" })).toBeInTheDocument();
});

it("hides the band while the separate worker runs, and offers removing it", async () => {
  agenda(agendaEvents, { service: "running", owner: "worker" });
  await screen.findByRole("button", { name: "Turn off reminders on this computer" });
  expect(screen.queryByText(/Meeting reminders|Calendar reminders|state is unavailable/)).not.toBeInTheDocument();
});

it("tells a remote browser to use the computer itself", async () => {
  agenda(agendaEvents, { local: false });
  expect(
    await screen.findByText("Open Calendar on this computer to turn on its background service for reminders."),
  ).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /reminders/ })).not.toBeInTheDocument();
});

it("points to the Calendar reminders setting first while it is off, never offering the background service", async () => {
  agenda(agendaEvents, { enabled: false });
  expect(await screen.findByText("Turn on Calendar reminders in Notification settings first.")).toBeInTheDocument();
  const row = screen.getByRole("group", { name: "Actions" });
  const settings = within(row).getByRole("link", { name: "Notification settings" });
  expect(row.querySelector("button, a")).toBe(settings);
  expect(settings).toHaveTextContent("Notification settings");
  expect(screen.queryByRole("button", { name: "Turn on background service" })).not.toBeInTheDocument();
});

it("says a remote browser that reminders are off, without the local first step", async () => {
  agenda(agendaEvents, { enabled: false, local: false });
  expect(await screen.findByText("Calendar reminders are off or unavailable.")).toBeInTheDocument();
});

it("offers the background service as the repair when the state is unknown, without saying they run", async () => {
  agenda(agendaEvents, { service: "unknown" });
  expect(
    await screen.findByText(
      "Reminders are on, but they could not be confirmed running here. Doctor shows the background service.",
    ),
  ).toBeInTheDocument();
  const row = screen.getByRole("group", { name: "Actions" });
  expect(row.querySelector("button, a")).toBe(within(row).getByRole("button", { name: "Turn on background service" }));
  expect(within(row).queryByRole("button", { name: "Turn off reminders on this computer" })).not.toBeInTheDocument();
});

it("announces Now and Next in one polite status line and nowhere else", async () => {
  const { container } = agenda();
  await screen.findByText("Standup");
  const status = screen.getByRole("status");
  expect(screen.getAllByRole("status")).toHaveLength(1);
  expect(status).toHaveClass("sr-only");
  expect(status).toHaveTextContent("Now: Standup, 12 min left. Next: Review with Anna in 1 h 42 min.");
  expect(container.querySelectorAll("[aria-live]")).toHaveLength(0);
  act(() => vi.advanceTimersByTime(15 * 60_000));
  expect(status).toHaveTextContent("Now: nothing. Next: Review with Anna in 1 h 27 min.");
});

it("says a meeting I said maybe to as running, with that word, and one I declined or did not answer never", async () => {
  const running = (id: string, response: string) =>
    meeting(id, id, "2026-11-08T07:00:00Z", "2026-11-08T07:30:00Z", { response });
  agenda([running("No thanks", "declined"), running("Open question", "pending"), running("Perhaps", "tentative")]);
  await screen.findByText("Perhaps");
  expect(screen.getByRole("status")).toHaveTextContent("Now: Perhaps (maybe), 12 min left. Next: nothing.");
});

it("takes every string from the catalogue", () => {
  const sources = import.meta.glob<string>(["./CalendarPanel.tsx", "../calendar/*.tsx"], {
    query: "?raw",
    import: "default",
    eager: true,
  });
  const source = Object.entries(sources)
    .filter(([file]) => !file.endsWith(".test.tsx"))
    .map(([, text]) => text)
    .join("\n");
  expect(source.length).toBeGreaterThan(1000);
  const code = source
    .replace(/\bt\((?:"[^"]*"|`[^`]*`)[^)]*\)/g, "t()")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
  expect(code.match(/"[A-Z][a-z]+[^"]*"/g) ?? []).toEqual([]);
  expect(code.match(/(?<![=-])>\s*[A-Za-z][^<>{}"]*</g) ?? []).toEqual([]);
});

it("opens the join link outside the app and draws no link for a meeting without one", async () => {
  vi.spyOn(browser, "isLocalServer").mockReturnValue(true);
  mockApi({
    "/api/org/calendar": weekOf([
      {
        ...baseEvent,
        title: "Test2",
        conference_url: "https://zoom.us/j/12345678901",
        url: "https://www.google.com/calendar/event?eid=abc",
      },
      { ...baseEvent, id: "two", title: "Plain" },
    ]),
    "/api/org/calendar-reminders-status": { enabled: true, service: "running" },
  });
  const user = userEvent.setup();
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <CalendarPanel onClose={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const row = (await screen.findByRole("button", { name: /Test2/ })).closest("li") as HTMLElement;
  const join = within(row).getByRole("link", { name: "Join Zoom meeting" });
  expect(join).toHaveAttribute("href", "https://zoom.us/j/12345678901");
  expect(join).toHaveAttribute("target", "_blank");
  expect(join).toHaveAttribute("rel", "noopener noreferrer");
  const plain = (await screen.findByRole("button", { name: /Plain/ })).closest("li") as HTMLElement;
  expect(within(plain).queryByRole("link")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /Plain/ }));
  const bare = await screen.findByRole("dialog", { name: "Plain" });
  expect(within(bare).queryByRole("button", { name: /^Join/ })).not.toBeInTheDocument();
});

it("shows focus time, out of office, tasks and birthdays apart from meetings, and the working place in the header", async () => {
  const join = { conference_url: "https://acme.zoom.us/j/9" };
  const { container } = agenda([
    meeting("focus", "Deep work", "2026-11-08T07:00:00Z", "2026-11-08T09:00:00Z", { kind: "focus_time", ...join }),
    meeting("ooo", "Vacation", "2026-11-07T23:00:00Z", "2026-11-08T23:00:00Z", {
      all_day: true,
      kind: "out_of_office",
    }),
    meeting("where", "Office · Berlin", "2026-11-07T23:00:00Z", "2026-11-08T23:00:00Z", {
      all_day: true,
      kind: "working_location",
    }),
    meeting("cake", "Ada Lovelace", "2026-11-07T23:00:00Z", "2026-11-08T23:00:00Z", {
      all_day: true,
      kind: "birthday",
    }),
    meeting("todo", "Send the report", "2026-11-08T15:00:00Z", "2026-11-08T15:30:00Z", { kind: "task" }),
    meeting("plan", "Planning", "2026-11-08T09:00:00Z", "2026-11-08T10:00:00Z", { kind: "from_gmail", ...join }),
  ]);
  await screen.findByText("Planning");
  const today = screen.getByRole("heading", { name: /^Today/ });
  expect(today).toHaveTextContent("Working location: Office · Berlin");
  const rows = screen.getAllByRole("listitem").filter((row) => row.querySelector(":scope > button[aria-pressed]"));
  const row = (title: string) => rows.find((item) => item.textContent?.includes(title)) as HTMLElement;
  expect(rows.some((item) => item.textContent?.includes("Office · Berlin"))).toBe(false);
  expect(row("Deep work")).toHaveTextContent("Focus time");
  expect(row("Vacation")).toHaveTextContent("Out of office");
  expect(row("Ada Lovelace")).toHaveTextContent("Birthday");
  expect(row("Send the report")).toHaveTextContent(/Due \d/);
  // Focus time runs right now, yet only a meeting runs, counts down or offers Join.
  expect(row("Deep work")).not.toHaveTextContent(/Now|left/);
  expect(within(row("Deep work")).queryByRole("link")).toBeNull();
  expect(within(row("Planning")).getByRole("link", { name: /^Join/ })).toBeInTheDocument();
  for (const title of ["Deep work", "Vacation", "Ada Lovelace", "Send the report"])
    expect(row(title).querySelector("svg[aria-hidden='true']")).not.toBeNull();
  await expectAccessible(container);
});
