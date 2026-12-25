// The records of a Heinzel's jobs (ADR 0194), as `_job_models.py` writes them. Every field is there in an answer.
import type { SchemaHeinzelAppearance } from "@/api/client";

export type Weekday = "mon" | "tue" | "wed" | "thu" | "fri" | "sat" | "sun";
export const WEEKDAYS: readonly Weekday[] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];

export type JobWhen = { times: string[]; days: Weekday[]; every_minutes: number | null };
export type JobCommand = {
  says: string;
  /** `{today}` and `{yesterday}` in a word are the dates of the run. */
  argv: string[];
  reading: string;
  timeout_seconds: number;
  /** Exit codes that count as an answer. */
  codes: number[];
  /** The parts of a JSON answer the Heinzel hears; empty: all of it. The run keeps the whole answer. */
  keep: string[];
};
export type MayCommands = { kind: "commands"; folder: string; commands: JobCommand[] };
export type DataKind = "work-items" | "mail" | "calendar" | "documents";
export const DATA_KINDS: readonly DataKind[] = ["work-items", "mail", "calendar", "documents"];
export type MayRead = { kind: "read"; data: DataKind };
export type May = MayCommands | MayRead;
export type Tell = "needs-you" | "every-time" | "never";

export type HeinzelJob = {
  job_id: string;
  title: string;
  task: string;
  when: JobWhen;
  may: May[];
  tell: Tell;
  minutes: number;
};

export type TakesOver = { what: string; where: string; beside: boolean };
export type NewHeinzel = {
  name: string;
  role: string;
  appearance: SchemaHeinzelAppearance | null;
  jobs: HeinzelJob[];
};

export type HeinzelAsk = {
  ask_id: string;
  session_id: string;
  by: "heinzel" | "person";
  why: string;
  job: HeinzelJob | null;
  heinzel: NewHeinzel | null;
  move: { workspace: string } | null;
  takes_over: TakesOver | null;
  digest: string;
  asked_at: string;
  state: "open" | "yes" | "no" | "replaced";
  answered_at: string | null;
  /** The job as it is approved today; null for a new one. */
  approved: HeinzelJob | null;
};

export type CommandAnswer = {
  says: string;
  command: string;
  outcome: "answered" | "failed" | "timed-out" | "missing" | "not-run";
  exit_code: number | null;
  seconds: number;
  output: string;
  cut: boolean;
};

export type JobRun = {
  run_id: string;
  job_id: string;
  meant_for: string | null;
  started_at: string;
  seconds: number | null;
  outcome: "running" | "done" | "failed" | "skipped";
  reason: string;
  report: string;
  answers: CommandAnswer[];
};

export type JobView = {
  job: HeinzelJob;
  state: "waiting" | "on" | "paused";
  problem: string;
  next_run: string | null;
  last_run: JobRun | null;
  open_ask: HeinzelAsk | null;
};

export type HeinzelJobs = {
  session_id: string;
  role: string;
  jobs: JobView[];
  asks: HeinzelAsk[];
  service: boolean;
  /** The workspace's time zone: a job's times are its times, wherever the person reads them. */
  zone: string;
  /** The person's home folder on the machine hz runs on. */
  home: string;
};
