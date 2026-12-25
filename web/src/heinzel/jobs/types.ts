// The records of a Heinzel's jobs (ADR 0194) as the API answers them: hz writes every field, so none is optional here.
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
type Full<T> = T extends (infer Item)[]
  ? Full<Item>[]
  : T extends object
    ? { [Key in keyof T]-?: Full<Exclude<T[Key], undefined>> }
    : T;

export type HeinzelJobs = Full<Schemas["HeinzelJobs"]>;
export type HeinzelAsk = HeinzelJobs["asks"][number];
export type JobView = HeinzelJobs["jobs"][number];
export type HeinzelJob = JobView["job"];
export type JobWhen = HeinzelJob["when"];
export type Weekday = JobWhen["days"][number];
export type Tell = HeinzelJob["tell"];
export type May = HeinzelJob["may"][number];
export type MayCommands = Extract<May, { kind: "commands" }>;
export type MayRead = Extract<May, { kind: "read" }>;
export type JobCommand = MayCommands["commands"][number];
export type DataKind = MayRead["data"];
export type TakesOver = NonNullable<HeinzelAsk["takes_over"]>;
export type JobRun = Full<Schemas["JobRun"]>;
export type CommandAnswer = JobRun["answers"][number];

export const WEEKDAYS: readonly Weekday[] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
export const DATA_KINDS: readonly DataKind[] = ["work-items", "mail", "calendar", "documents"];
/** What the form offers: hz refuses a job that reads mail or documents, because no operation can yet (`_job_reads.py`). */
export const OFFERED_KINDS: readonly DataKind[] = ["calendar", "work-items"];
/** Words of a command that hz replaces with a date, only when they stand alone. */
export const DATES = ["{today}", "{yesterday}"] as const;
