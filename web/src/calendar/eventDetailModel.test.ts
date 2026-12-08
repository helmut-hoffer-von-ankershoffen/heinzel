import { describe, expect, it } from "vitest";
import { guestCount, guestGroups, linkPieces, notesMarkdown, timeSpan, withheldFields } from "./eventDetailModel";
import type { CardEvent } from "./meetings";

const base: CardEvent = {
  id: "e",
  title: "Planning",
  start: "2026-11-16T12:00:00Z",
  end: "2026-11-16T13:00:00Z",
  all_day: false,
};

describe("guestGroups", () => {
  it("groups every guest by answer, in order, with optional guests last and the organizer marked", () => {
    const groups = guestGroups({
      ...base,
      organizer: { name: "Ada", email: "ada@example.com" },
      attendees: [
        { name: "Bob", email: "bob@example.com", response: "declined" },
        { name: "Cy", email: "cy@example.com", response: "accepted", optional: true },
        { name: "Ada", email: "ADA@example.com", response: "accepted" },
        { email: "dee@example.com", response: "tentative" },
        { name: "Eve", email: "eve@example.com" },
        { name: "Bob again", email: "bob@example.com", response: "accepted" },
      ],
    });
    expect(groups.map((group) => [group.answer, group.guests.map((guest) => guest.label)])).toEqual([
      ["accepted", ["Ada", "Cy"]],
      ["tentative", ["dee@example.com"]],
      ["pending", ["Eve"]],
      ["declined", ["Bob"]],
    ]);
    const accepted = groups[0]?.guests ?? [];
    expect(accepted[0]).toMatchObject({ organizer: true, optional: false, email: "ADA@example.com" });
    expect(accepted[1]).toMatchObject({ organizer: false, optional: true });
    // An address shown as the name is not repeated.
    expect(groups[1]?.guests[0]?.email).toBeNull();
    expect(guestCount(groups)).toBe(5);
  });

  it("puts everyone under one group when the calendar says no one's answer", () => {
    const groups = guestGroups({ ...base, attendees: [{ name: "Ada" }, { email: "bob@example.com" }, {}] });
    expect(groups).toEqual([
      {
        answer: "unknown",
        guests: [
          { label: "Ada", email: null, optional: false, organizer: false },
          { label: "bob@example.com", email: null, optional: false, organizer: false },
        ],
      },
    ]);
  });

  it("has no groups without guests", () => {
    expect(guestGroups(base)).toEqual([]);
  });
});

describe("withheldFields", () => {
  it("names the fields the calendar left out, in the sheet's order", () => {
    expect(withheldFields({ ...base, withheld: ["description", "attendees", "location"] })).toEqual([
      "location",
      "attendees",
      "description",
    ]);
  });

  it("never shares the notes of a private event", () => {
    expect(withheldFields({ ...base, private: true })).toEqual(["description"]);
    expect(withheldFields({ ...base, private: true, withheld: ["description"] })).toEqual(["description"]);
  });

  it("is empty when everything is shared", () => {
    expect(withheldFields({ ...base, withheld: [] })).toEqual([]);
  });
});

describe("timeSpan", () => {
  it("shows one day's times in the calendar's zone", () => {
    expect(timeSpan(base, "Europe/Berlin")).toBe("Mon 16 Nov, 13:00 – 14:00");
  });

  it("names both days of a span over midnight", () => {
    expect(timeSpan({ ...base, start: "2026-11-16T22:30:00Z", end: "2026-11-17T00:30:00Z" }, "UTC")).toBe(
      "Mon 16 Nov, 22:30 – Tue 17 Nov, 00:30",
    );
  });

  it("shows the days of an all-day event, its end exclusive", () => {
    const day = { ...base, all_day: true, start: "2026-11-16T00:00:00Z", end: "2026-11-17T00:00:00Z" };
    expect(timeSpan(day, "UTC")).toBe("Mon 16 Nov");
    expect(timeSpan({ ...day, end: "2026-11-19T00:00:00Z" }, "UTC")).toBe("Mon 16 Nov – Wed 18 Nov");
  });
});

describe("linkPieces", () => {
  it("makes https links clickable and keeps everything else as text", () => {
    expect(linkPieces("Doc: https://docs.example.com/a?b=1. Old: http://plain.example.com <b>x</b>")).toEqual([
      { text: "Doc: " },
      { text: "https://docs.example.com/a?b=1", href: "https://docs.example.com/a?b=1" },
      { text: ". Old: http://plain.example.com <b>x</b>" },
    ]);
  });

  it("never links a script or a credential-bearing address", () => {
    const notes = "javascript:alert(1) https://user:pw@example.com/x";
    expect(linkPieces(notes)).toEqual([{ text: notes }]);
  });
});

describe("notesMarkdown", () => {
  it("escapes every mark Markdown would read, keeps line breaks and turns only https links into links", () => {
    expect(notesMarkdown("1. *Numbers* <b>x</b>\nSee https://docs.example.com/q4.")).toBe(
      "1\\. \\*Numbers\\* \\<b\\>x\\<\\/b\\>\\\nSee <https://docs.example.com/q4>\\.",
    );
  });
});
