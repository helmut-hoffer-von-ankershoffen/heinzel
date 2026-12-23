import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { expectAccessible } from "@/test/render";
import { EventDetail, useEventDetail } from "./EventDetail";
import type { CardEvent } from "./meetings";

const event: CardEvent = {
  id: "e",
  title: "Quarterly planning",
  start: "2026-11-16T12:00:00Z",
  end: "2026-11-16T13:00:00Z",
  all_day: false,
  location: "Berlin office",
  rooms: ["Room Ada", "Projector"],
  conference_url: "https://meet.google.com/abc-defg-hij",
  url: "https://calendar.google.com/event?eid=1",
  organizer: { name: "Ada Lovelace", email: "ada@example.com" },
  response: "tentative",
  attendees: [
    { name: "Ada Lovelace", email: "ada@example.com", response: "accepted" },
    { name: "Bob", email: "bob@example.com", response: "accepted", optional: true },
    { name: "Cy", email: "cy@example.com", response: "declined" },
    { name: "Dee", email: "dee@example.com", response: "pending" },
  ],
  description: "Agenda:\n1. Numbers\nSlides https://docs.example.com/q4 <script>alert(1)</script>",
  kind: "default",
};

afterEach(() => vi.restoreAllMocks());

const show = (shown: CardEvent, onClose = () => undefined) =>
  render(
    <div className="relative h-[600px]">
      <EventDetail event={shown} zone="UTC" webLabel="Google Calendar" onClose={onClose} />
    </div>,
  );

/** A row that opens the sheet, as the panel's rows do. */
function Harness() {
  const detail = useEventDetail<CardEvent>();
  const [closed, setClosed] = useState(0);
  return (
    <div className="relative">
      <button type="button" onClick={(click) => detail.open(event, click.currentTarget)}>
        Row
      </button>
      <span>closed {closed}</span>
      {detail.event && (
        <EventDetail
          event={detail.event}
          zone="UTC"
          onClose={() => {
            detail.close();
            setClosed((count) => count + 1);
          }}
        />
      )}
    </div>
  );
}

describe("EventDetail", () => {
  it("shows every field the event carries, the guests grouped with counts", async () => {
    const { container } = show(event);
    const dialog = screen.getByRole("dialog", { name: "Quarterly planning" });
    expect(dialog).toHaveTextContent("Mon 16 Nov, 12:00 – 13:00");
    expect(dialog).toHaveTextContent("Times in UTC");
    expect(dialog).toHaveTextContent("Berlin office");
    expect(dialog).toHaveTextContent("Room Ada, Projector");
    expect(dialog).toHaveTextContent("OrganizerAda Lovelace");
    expect(dialog).toHaveTextContent("Your answerMaybe");
    expect(within(dialog).getByRole("button", { name: "Join Google Meet" })).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Open in Google Calendar" })).toBeVisible();
    const guests = within(dialog).getByRole("region", { name: "Guests (4)" });
    expect(within(guests).getByRole("heading", { name: "Accepted (2)" })).toBeVisible();
    expect(within(guests).getByRole("heading", { name: "No answer yet (1)" })).toBeVisible();
    expect(within(guests).getByRole("heading", { name: "Declined (1)" })).toBeVisible();
    expect(guests).toHaveTextContent("Ada Lovelace ada@example.com · organizer");
    expect(guests).toHaveTextContent("Bob bob@example.com · optional");
    expect(dialog.querySelector("[data-withheld]")).toBeNull();
    await expectAccessible(container);
  });

  it("renders the agenda as text with only https links, never as markup", () => {
    show(event);
    const notes = screen.getByRole("region", { name: "Agenda" });
    expect(notes).toHaveTextContent("<script>alert(1)</script>");
    expect(notes.querySelector("script")).toBeNull();
    const link = within(notes).getByRole("link", { name: "https://docs.example.com/q4" });
    expect(link).toHaveAttribute("href", "https://docs.example.com/q4");
    expect(link.getAttribute("rel")).toContain("noopener");
    // Plain text stays plain: the numbered lines are no Markdown list, the angle brackets no tags.
    expect(notes.querySelector("ol, ul, strong, em")).toBeNull();
    expect(notes).toHaveTextContent("1. Numbers");
  });

  it("says which fields the calendar did not share instead of leaving them blank", () => {
    show({
      ...event,
      private: true,
      description: null,
      withheld: ["attendees", "rooms"],
      kind: "focus_time",
    });
    const dialog = screen.getByRole("dialog");
    const withheld = [...dialog.querySelectorAll("[data-withheld]")].map((node) => node.getAttribute("data-withheld"));
    expect(withheld).toEqual(["rooms", "attendees", "description"]);
    for (const row of dialog.querySelectorAll("[data-withheld]"))
      expect(row).toHaveTextContent("Not shared by the calendar");
    expect(within(dialog).queryByRole("region", { name: /^Guests/ })).toBeNull();
    expect(dialog).not.toHaveTextContent("Room Ada");
    expect(dialog).toHaveTextContent("Private");
    expect(dialog).toHaveTextContent("KindFocus time");
  });

  it("closes on Escape and gives the focus back to the row that opened it", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((step) => {
      step(0);
      return 0;
    });
    render(<Harness />);
    const row = screen.getByRole("button", { name: "Row" });
    row.focus();
    await user.keyboard("{Enter}");
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Close details" })).toHaveFocus();
    // Tab stays inside the sheet.
    await user.keyboard("{Shift>}{Tab}{/Shift}");
    expect(dialog.contains(document.activeElement)).toBe(true);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("closed 1")).toBeInTheDocument();
    expect(row).toHaveFocus();
  });

  it("gives the focus back to a clicked row the browser did not focus, as WebKit does", async () => {
    render(<Harness />);
    const row = screen.getByRole("button", { name: "Row" });
    // A click event without focus: what WebKit does on a button, unlike Chromium.
    fireEvent.click(row);
    expect(row).not.toHaveFocus();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(row).toHaveFocus());
  });

  it("never takes the focus from someone who is on the next row a frame later", () => {
    const frames: FrameRequestCallback[] = [];
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((step) => frames.push(step));
    render(
      <>
        <Harness />
        <button type="button">Next row</button>
      </>,
    );
    const row = screen.getByRole("button", { name: "Row" });
    row.focus();
    fireEvent.click(row);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(row).toHaveFocus();
    const next = screen.getByRole("button", { name: "Next row" });
    next.focus();
    for (const step of frames) step(0);
    expect(next).toHaveFocus();
  });
});
