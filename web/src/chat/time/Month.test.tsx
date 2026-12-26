import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { addMonths, Month, weeksOf } from "./Month";

const days = [
  { day: "2026-11-30", place: 1, said: 3, runs: 0 },
  { day: "2026-12-08", place: 40, said: 1, runs: 0 },
  { day: "2026-12-10", place: 60, said: 0, runs: 9 },
];

function Shown({ onDay }: { onDay: (day: { day: string }) => void }) {
  const [month, setMonth] = useState("2026-12");
  return <Month month={month} days={days} today="2026-12-26" here="2026-12-08" onMonth={setMonth} onDay={onDay} />;
}

describe("the months", () => {
  it("follow each other over the turn of a year, and begin on a Monday", () => {
    expect([addMonths("2026-12", 1), addMonths("2026-01", -1), addMonths("2026-05", -17)]).toEqual([
      "2027-01",
      "2025-12",
      "2024-12",
    ]);
    const weeks = weeksOf("2026-12");
    expect([weeks[0]?.[0], weeks.at(-1)?.at(-1), weeks.length]).toEqual(["2026-11-30", "2027-01-03", 5]);
  });
});

describe("a month of the talk", () => {
  it("tells apart talk, jobs and silence, and goes to a day with one press", () => {
    const onDay = vi.fn();
    render(<Shown onDay={onDay} />);
    expect(screen.getByRole("button", { name: /^Tuesday,? 8 December, 1 message of yours$/ })).toHaveAttribute(
      "aria-current",
      "date",
    );
    fireEvent.click(screen.getByRole("button", { name: /10 December, only jobs spoke/ }));
    expect(onDay).toHaveBeenCalledWith(days[2]);
    const silent = screen.getByRole("button", { name: /\b9 December, nothing was said/ });
    expect(silent).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(silent);
    expect(onDay).toHaveBeenCalledTimes(1);
  });

  it("is walked with the arrow keys, into the month before too, and has one tab stop", () => {
    render(<Shown onDay={() => {}} />);
    const start = screen.getByRole("button", { name: /\b8 December/ });
    start.focus();
    fireEvent.keyDown(start, { key: "ArrowLeft" });
    expect(document.activeElement).toHaveAccessibleName(/7 December/);
    fireEvent.keyDown(document.activeElement as Element, { key: "ArrowUp" });
    expect(document.activeElement).toHaveAccessibleName(/30 November, 3 messages of yours/);
    expect(document.querySelectorAll('td [tabindex="0"]')).toHaveLength(1);
    fireEvent.keyDown(document.activeElement as Element, { key: "PageUp" });
    expect(document.activeElement, "nothing was said before that month").toHaveAccessibleName(/30 November/);
  });
});
