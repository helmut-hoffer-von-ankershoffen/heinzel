import { expect, it } from "vitest";
import type { JobWhen } from "./types";
import { momentWords, whenWords } from "./when";

const when = (more: Partial<JobWhen>): JobWhen => ({ times: [], days: [], every_minutes: null, ...more });

it.each<[Partial<JobWhen>, string]>([
  [{ times: ["07:25", "00:25"] }, "Every day at 00:25 and 07:25"],
  [{ times: ["08:00"], days: ["mon"] }, "Mondays at 08:00"],
  [{ times: ["08:00"], days: ["fri", "mon", "wed"] }, "Mondays, Wednesdays and Fridays at 08:00"],
  [{ times: ["08:00"], days: ["mon", "tue", "wed", "thu", "fri"] }, "Weekdays at 08:00"],
  [{ times: ["10:00"], days: ["sun", "sat"] }, "Weekends at 10:00"],
  [{ times: ["10:00"], days: ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] }, "Every day at 10:00"],
  [{ every_minutes: 30 }, "Every 30 minutes"],
  [{ every_minutes: 60 }, "Every hour, on the hour"],
  [{ every_minutes: 240 }, "Every 4 hours"],
  [{}, "Only when you ask"],
])("says %j as %s", (given, words) => expect(whenWords(when(given))).toBe(words));

it("says the next run in the workspace's zone, wherever it is read", () => {
  const now = new Date("2026-03-04T20:00:00Z"); // Wednesday 21:00 in Berlin
  const at = (iso: string) => momentWords(iso, "Europe/Berlin", now);
  expect(at("2026-03-04T21:30:00Z")).toBe("today at 22:30");
  expect(at("2026-03-04T23:25:00Z")).toBe("tomorrow at 00:25");
  expect(at("2026-03-03T23:25:00Z")).toBe("today at 00:25");
  expect(at("2026-03-03T06:25:00Z")).toBe("yesterday at 07:25");
  expect(at("2026-03-09T07:00:00Z")).toBe("on Monday at 08:00");
  expect(at("2026-04-09T06:00:00Z")).toBe("on 9 April at 08:00");
  expect(momentWords("2026-03-04T23:25:00Z", "America/New_York", now)).toBe("today at 18:25");
});
