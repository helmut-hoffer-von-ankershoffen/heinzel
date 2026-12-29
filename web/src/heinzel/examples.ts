// What one could begin with: an example says its time and its words, and a press on it gives the Heinzel exactly that.
import { t } from "@/i18n";
import type { DataKind, HeinzelJob, HeinzelJobs, Weekday } from "./jobs/types";

export type Example = {
  says: string;
  job: HeinzelJob;
  /** What it has to look at for that: the question for it comes with the same press, not at seven the next morning. */
  reads?: DataKind;
};

/** A thing it does by itself, before anything is said about it: at seven, and with a notification each time. */
export const EMPTY_JOB: HeinzelJob = {
  job_id: "",
  title: "",
  task: "",
  when: {
    times: ["07:00"],
    days: [],
    every_minutes: null,
    first: null,
    last: null,
    but: null,
    of_month: null,
    not_after: null,
  },
  tell: "every-time",
  today: false,
  with_sound: false,
  thinking: null,
  runs_on: null,
  skill: null,
  setup: null,
};

const example = (key: "day" | "thought" | "dinners" | "week", time: string, ...days: Weekday[]): Example => ({
  says: t(`page.example.${key}`),
  job: {
    ...EMPTY_JOB,
    title: t(`page.example.${key}.title`),
    task: t(`page.example.${key}.task`),
    when: { ...EMPTY_JOB.when, times: [time], days },
  },
});

/** Three of them. What is on today only where hz can read a calendar: `jobs` says so, and a new one has none yet. */
export function examplesFor(jobs?: Pick<HeinzelJobs, "readable" | "sources">): Example[] {
  const calendar =
    jobs?.readable.includes("calendar") && !jobs.sources.find(({ data }) => data === "calendar")?.problem;
  return [
    ...(calendar ? [{ ...example("day", "07:00"), reads: "calendar" as const }] : []),
    example("thought", "07:00"),
    example("dinners", "18:00", "sun"),
    example("week", "17:00", "fri"),
  ].slice(0, 3);
}
