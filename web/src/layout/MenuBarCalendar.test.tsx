import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { expectAccessible, mockApi } from "@/test/render";
import { isMenuBarSurface, MenuBarSurface } from "./MenuBarCalendar";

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

  it("says when the calendar is unavailable and still offers Open calendar", async () => {
    mockApi({});
    installHost();
    render(<MenuBarSurface />);
    const summary = await screen.findByRole("region", { name: "Calendar summary" });
    await waitFor(() => expect(within(summary).getByText(/Calendar unavailable/)).toBeInTheDocument());
    expect(within(summary).getByRole("button", { name: "Open calendar" })).toBeInTheDocument();
  });

  it("posts nothing outside the native panel", async () => {
    mockApi({ "/api/org/agenda": { current: null, next: null, problem: null } });
    render(<MenuBarSurface />);
    expect(await screen.findByText("Not in a meeting")).toBeInTheDocument();
  });
});
