import { describe, expect, it } from "vitest";
import { isMeeting } from "./DayWeek";

const base = { id: "a", title: "a", start: "2026-12-07T14:00:00Z", end: "2026-12-07T15:00:00Z", all_day: false };

describe("event kinds", () => {
  it("counts only default and mail events as meetings", () => {
    expect(isMeeting(base)).toBe(true);
    expect(isMeeting({ ...base, kind: "default" })).toBe(true);
    expect(isMeeting({ ...base, kind: "from_gmail" })).toBe(true);
    for (const kind of ["focus_time", "out_of_office", "working_location", "task", "birthday"] as const)
      expect(isMeeting({ ...base, kind })).toBe(false);
  });
});
