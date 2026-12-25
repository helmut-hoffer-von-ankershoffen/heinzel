// The records of a Heinzel's jobs (ADR 0194) as the API answers them: hz writes every field, so none is optional here.
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
type Full<T> = T extends (infer Item)[]
  ? Full<Item>[]
  : T extends object
    ? { [Key in keyof T]-?: Full<Exclude<T[Key], undefined>> }
    : T;

export type HeinzelJobs = Full<Schemas["HeinzelJobs"]>;
/** What hz answers to a press; after a yes to a new Heinzel, `created` is its session. */
export type Answered = HeinzelJobs & { created?: string | null };
export type HeinzelAsk = HeinzelJobs["asks"][number];
export type JobView = HeinzelJobs["jobs"][number];
/** `today`: its report stands on Today. */
export type HeinzelJob = JobView["job"] & { today?: boolean };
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
/** The same kinds as the form shows them: what everybody has comes first. */
export const SHOWN_KINDS: readonly DataKind[] = ["calendar", "mail", "work-items", "documents"];
/** Words of a command that hz replaces with a date, only when they stand alone. */
export const DATES = ["{today}", "{yesterday}"] as const;
