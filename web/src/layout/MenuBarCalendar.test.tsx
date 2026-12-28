import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { expectAccessible, mockApi } from "@/test/render";
import { isMenuBarSurface, MenuBarSurface, menuBarMode } from "./MenuBarCalendar";

type Posted = { type: string; value?: number };

function installHost(): Posted[] {
  const posted: Posted[] = [];
  (window as unknown as { webkit: unknown }).webkit = {
    messageHandlers: { heinzelMenuBar: { postMessage: (message: Posted) => posted.push(message) } },
  };
  return posted;
}

describe("Menu bar calendar surface", () => {
  afterEach(() => {
    vi.useRealTimers();
    delete (window as unknown as { webkit?: unknown }).webkit;
    vi.restoreAllMocks();
  });

  it("is selected only by its surface query", () => {
    expect(isMenuBarSurface(new URL("https://example.test/?surface=menubar-calendar") as unknown as Location)).toBe(
      true,
    );
    expect(isMenuBarSurface(new URL("https://example.test/?surface=other") as unknown as Location)).toBe(false);
    expect(isMenuBarSurface(new URL("https://example.test/heinzel") as unknown as Location)).toBe(false);
  });

  it("shows the footer's Now and Next, offers Join and asks the host to open the calendar", async () => {
    const now = Date.now();
    const current = {
      id: "1",
      title: "Standup",
      start: new Date(now - 300_000).toISOString(),
      end: new Date(now + 600_000).toISOString(),
      conference_url: "https://meet.example.test/abc",
    };
    const next = {
      id: "2",
      title: "Review",
      start: new Date(now + 1_200_000).toISOString(),
      end: new Date(now + 1_800_000).toISOString(),
    };
    mockApi({
      "/api/org/agenda": { current, next, problem: null },
      "/api/org/calendar": { events: [], problem: null },
    });
    const posted = installHost();
    const user = userEvent.setup();
    const { container } = render(<MenuBarSurface />);
    const summary = await screen.findByRole("region", { name: "Calendar summary" });
    expect(await within(summary).findByText("In Standup")).toBeInTheDocument();
    expect(within(summary).getByText(/Next: Review/)).toBeInTheDocument();
    expect(within(summary).getByRole("link", { name: "Join Standup" })).toHaveAttribute(
      "href",
      "https://meet.example.test/abc",
    );
    expect(posted).toContainEqual({ type: "ready" });
    expect(posted.some((message) => message.type === "height")).toBe(true);
    await user.click(within(summary).getByRole("button", { name: "Open calendar" }));
    expect(posted.at(-1)).toEqual({ type: "open-calendar" });
    await expectAccessible(container);
  });

  it("tells my answer to each meeting and lists none I declined", async () => {
    const now = Date.now();
    const meeting = (title: string, from: number, response: string | null) => ({
      id: title,
      title,
      start: new Date(now + from * 60_000).toISOString(),
      end: new Date(now + (from + 20) * 60_000).toISOString(),
      all_day: false,
      response,
    });
    const current = meeting("Standup", -5, "tentative");
    const asked = meeting("Supplier review", 20, "pending");
    const next = meeting("Planning", 30, "accepted");
    const declined = meeting("No thanks", 60, "declined");
    const maybe = meeting("Perhaps", 90, "tentative");
    mockApi({
      "/api/org/agenda": { current, next, asked, unanswered: 1, problem: null },
      "/api/org/calendar": { events: [current, asked, next, declined, maybe], problem: null },
    });
    installHost();
    const { container } = render(<MenuBarSurface />);
    const then = await screen.findByRole("region", { name: "Then" });
    expect(within(then).getAllByRole("listitem")).toHaveLength(1);
    expect(then).toHaveTextContent(/Perhaps .*Maybe$/);
    expect(screen.queryByText(/No thanks/)).not.toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Now" })).getByText("Maybe")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(/^In Standup \(maybe\), \d+ min left/);
    expect(screen.getByRole("region", { name: "Your answer" })).toHaveTextContent(/Supplier review Not answered$/);
    expect(screen.getByRole("region", { name: "Next" }).querySelector("[data-answer]")).toBeNull();
    await expectAccessible(container);
  });

  it("says when the calendar is unavailable and still offers Open calendar", async () => {
    mockApi({});
    installHost();
    render(<MenuBarSurface />);
    const summary = await screen.findByRole("region", { name: "Calendar summary" });
    await waitFor(() => expect(within(summary).getByText(/Calendar unavailable/)).toBeInTheDocument());
    expect(within(summary).getByRole("button", { name: "Open calendar" })).toBeInTheDocument();
  });

  it("keeps the last meetings when one refresh fails, and says since when", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const now = Date.now();
    const meeting = {
      id: "1",
      title: "Standup",
      start: new Date(now - 600_000).toISOString(),
      end: new Date(now + 1_200_000).toISOString(),
    };
    let up = true;
    mockApi({
      "/api/org/agenda": () =>
        up ? { current: meeting, next: null, problem: null } : new Response("busy", { status: 503 }),
      "/api/org/calendar": { events: [], problem: null },
    });
    render(<MenuBarSurface />);
    const summary = await screen.findByRole("region", { name: "Calendar summary" });
    expect(await within(summary).findByText("In Standup")).toBeInTheDocument();
    up = false;
    await act(() => vi.advanceTimersByTimeAsync(61_000)); // the agenda is read once a minute
    expect(await within(summary).findByText(/^Offline · as of \d\d:\d\d$/)).toBeInTheDocument();
    expect(within(summary).getByText("In Standup")).toBeInTheDocument();
    expect(within(summary).queryByText(/Calendar unavailable/)).not.toBeInTheDocument();
  });

  it("posts nothing outside the native panel", async () => {
    mockApi({ "/api/org/agenda": { current: null, next: null, problem: null } });
    render(<MenuBarSurface />);
    expect(await screen.findByText("Not in a meeting")).toBeInTheDocument();
  });

  it("takes the panel's mode only from light or dark", () => {
    const at = (query: string) =>
      new URL(`https://example.test/?surface=menubar-calendar${query}`) as unknown as Location;
    expect(menuBarMode(at("&mode=dark"))).toBe("dark");
    expect(menuBarMode(at("&mode=light"))).toBe("light");
    expect(menuBarMode(at("&mode=sepia"))).toBeNull();
    expect(menuBarMode(at(""))).toBeNull();
  });

  it.each([
    ["all", [{ id: "a" }, { id: "b" }], [], "All 2 calendars"],
    ["some", [{ id: "a" }, { id: "b" }, { id: "c" }], ["b"], "2 of 3 calendars"],
  ])("says which calendars it reads (%s) and has no Calendar title", async (_name, calendars, excluded, line) => {
    mockApi({
      "/api/org/agenda": { current: null, next: null, problem: null },
      "/api/org/calendar": { events: [], calendars, excluded, problem: null },
    });
    installHost();
    render(<MenuBarSurface />);
    const summary = await screen.findByRole("region", { name: "Calendar summary" });
    expect(await within(summary).findByText(line)).toBeInTheDocument();
    expect(within(summary).queryByText("Calendar")).not.toBeInTheDocument();
  });

  it("leaves the selection line out while the calendars are unknown, and keeps the title in the embedded panel", async () => {
    mockApi({
      "/api/org/agenda": { current: null, next: null, problem: null },
      "/api/org/calendar": { events: [], problem: null },
    });
    installHost();
    const { unmount } = render(<MenuBarSurface />);
    await screen.findByText("Not in a meeting");
    expect(screen.queryByText(/^(All )?\d+( of \d+)? calendars?$/)).not.toBeInTheDocument();
    unmount();
    render(<MenuBarSurface surface="panel" />);
    expect(await screen.findByText("Calendar")).toBeInTheDocument();
  });
});
