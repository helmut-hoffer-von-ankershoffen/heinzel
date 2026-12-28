import { expect, it } from "vitest";
import { helga, job, kuno, view } from "@/test/jobs";
import type { HeinzelJobs, JobWhen } from "./types";
import { createdWords, momentWords, timeWords, whenWords } from "./when";

const when = (more: Partial<JobWhen>): JobWhen => ({
  times: [],
  days: [],
  every_minutes: null,
  first: null,
  last: null,
  but: null,
  of_month: null,
  not_after: null,
  ...more,
});
const hours = (from: number, to: number) =>
  Array.from({ length: to - from + 1 }, (_, index) => `${String(from + index).padStart(2, "0")}:00`);
const WORK: JobWhen["days"] = ["mon", "tue", "wed", "thu", "fri"];

it.each<[Partial<JobWhen>, string]>([
  [{ times: ["07:25", "00:25"] }, "Every day at 00:25 and 07:25"],
  [{ times: ["08:00"], days: ["mon"] }, "Mondays at 08:00"],
  [{ times: ["08:00"], days: ["fri", "mon", "wed"] }, "Mondays, Wednesdays and Fridays at 08:00"],
  [{ times: ["08:00"], days: WORK }, "Weekdays at 08:00"],
  [{ times: ["10:00"], days: ["sun", "sat"] }, "Weekends at 10:00"],
  [{ times: ["10:00"], days: ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] }, "Every day at 10:00"],
  [{ every_minutes: 30 }, "Every 30 minutes, day and night"],
  [{ every_minutes: 60 }, "Every hour, on the hour, day and night"],
  [{ every_minutes: 240 }, "Every 4 hours, on the hour, day and night"],
  [{ every_minutes: 1440 }, "Every day at 00:00"],
  [{ every_minutes: 120, first: "08:00", last: "22:00" }, "Every 2 hours from 08:00 to 22:00"],
  [
    { every_minutes: 15, first: "09:00", last: "17:00", days: ["mon", "tue", "wed", "thu", "fri"] },
    "Weekdays, every 15 minutes from 09:00 to 17:00",
  ],
  [{ times: hours(8, 22) }, "Every hour from 8:00 to 22:00"],
  [{ times: hours(8, 18).reverse(), days: WORK }, "Weekdays, every hour from 8:00 to 18:00"],
  // Not every hour in between, or not the full one: each time is said.
  [{ times: ["08:00", "09:00", "11:00"] }, "Every day at 08:00, 09:00 and 11:00"],
  [{ times: ["08:30", "09:30", "10:30"] }, "Every day at 08:30, 09:30 and 10:30"],
  [{ times: ["06:00"], of_month: ["1"] }, "On the 1st of each month at 06:00"],
  [{ times: ["06:00"], of_month: ["2", "15", "last"] }, "On the 2nd, the 15th and the last day of each month at 06:00"],
  [{ times: ["06:00"], of_month: ["31"] }, "On the 31st of each month (or its last day) at 06:00"],
  [{ times: ["06:00"], of_month: ["first workday"] }, "On the first workday of each month at 06:00"],
  [{ times: hours(8, 18), of_month: ["last fri"] }, "On the last Friday of each month, every hour from 8:00 to 18:00"],
  [{ times: ["04:00"], not_after: "05:30" }, "Every day at 04:00, if missed not after 05:30"],
  [{}, "Only when you ask"],
])("says %j as %s", (given, words) => expect(whenWords(when(given))).toBe(words));

it("names a job beside its time of the day, and an only job that runs often by its time alone", () => {
  expect(timeWords(kuno.jobs[0] ?? job(), true)).toBe("Every hour, on the hour, day and night");
  expect(timeWords(job({ when: when({ times: hours(8, 22) }) }), true)).toBe("Every hour from 8:00 to 22:00");
  expect(timeWords(job({ title: "Say the time", when: when({ times: hours(8, 22) }) }), false)).toBe(
    "Say the time, every hour from 8:00 to 22:00",
  );
  expect(timeWords(job({ title: "The rent", when: when({ times: ["06:00"], of_month: ["1"] }) }), true)).toBe(
    "The rent, on the 1st of each month at 06:00",
  );
  expect(timeWords(helga.jobs[0] ?? job(), true)).toBe("Morning brief, every day at 07:00");
});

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

const base = { service: true, zone: "Europe/Berlin", problem: null } satisfies Partial<HeinzelJobs>;
const ran = (outcome: "done" | "failed", reason = "") => ({
  ...(view().last_run as NonNullable<HeinzelJobs["jobs"][number]["last_run"]>),
  outcome,
  reason,
});

it.each([
  [{}, "Created. The first notification is on its way, the next one comes at 13:00."],
  [{ last_run: ran("done") }, "Created. The first notification has been sent, the next one comes at 13:00."],
  [
    { last_run: ran("failed", "The model did not answer.") },
    "Created, but the first time did not work. The model did not answer. The next one comes at 13:00.",
  ],
  [
    { job: helga.jobs[0], next_run: "2026-03-05T06:00:00Z" },
    "Created. Helga is writing the first report for your Today page, the next one comes tomorrow at 07:00.",
  ],
  [
    { job: helga.jobs[0], next_run: "2026-03-05T06:00:00Z", last_run: ran("done") },
    "Created. The first report is on your Today page, the next one comes tomorrow at 07:00.",
  ],
  [
    { job: job({ ...helga.jobs[0], today: false }), next_run: "2026-03-05T06:00:00Z" },
    "Created. Helga is writing the first report, the next one comes tomorrow at 07:00.",
  ],
])("says after the press only what hz knows: %#", (more, words) => {
  const jobs = [view({ job: kuno.jobs[0], next_run: "2026-03-04T12:00:00Z", last_run: null, ...more })];
  const now = new Date("2026-03-04T11:20:00Z");
  expect(createdWords("Helga", { ...base, jobs }, now)).toBe(words);
  expect(createdWords("Helga", { ...base, jobs, service: false }, now)).toMatch(
    /\. Nothing starts by itself yet, because the background service is off\.$/,
  );
  const problem = "Heinzels can't work through Codex yet. Choose another AI in Settings, AI.";
  expect(createdWords("Helga", { ...base, jobs, problem }, now)).toBe(`Created, but it can't work yet. ${problem}`);
});

it("says the single days that are different, and only those to come", () => {
  const now = new Date("2026-03-04T09:00:00");
  const but = [
    { day: "2026-03-20", at: [] },
    { day: "2026-03-05", at: ["20:00"] },
    { day: "2026-03-03", at: ["09:00"] },
  ];
  expect(whenWords(when({ times: ["18:00"], but }), now)).toBe(
    "Every day at 18:00, but tomorrow at 20:00 and not on 20 March",
  );
  expect(whenWords(when({ times: ["18:00"], but }), new Date("2026-03-05T09:00:00"))).toBe(
    "Every day at 18:00, but today at 20:00 and not on 20 March",
  );
});
