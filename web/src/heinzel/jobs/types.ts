// The records of a Heinzel's jobs (ADR 0194) as the API answers them: hz writes every field, so none is optional here.
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
/** What hz leaves out when there is nothing to say: the trigger of a task that runs at times (ADR 0264). */
type LeftOut = "rule" | "aside";
/** A record as hz writes it, with every field. */
export type Full<T> = T extends (infer Item)[]
  ? Full<Item>[]
  : T extends object
    ? { [Key in keyof T as Key extends LeftOut ? never : Key]-?: Full<Exclude<T[Key], undefined>> } & {
        [Key in keyof T as Key extends LeftOut ? Key : never]?: Full<T[Key]>;
      }
    : T;

export type HeinzelJobs = Full<Schemas["HeinzelJobs"]>;
/** What hz answers to a press; after a yes to a new Heinzel, `created` is its session, after one to a change of
 * another one `changed` says which. */
export type Answered = Full<Schemas["Answered"]>;
export type HeinzelAsk = HeinzelJobs["asks"][number];
/** What came of a card, or of the Undo button hz put under an answer. */
export type CardDone = HeinzelJobs["done"][number];
/** What a Heinzel asks about the limit of its jobs' day. */
export type DayAsk = NonNullable<HeinzelAsk["day"]>;
export type NewHeinzel = NonNullable<HeinzelAsk["heinzel"]>;
/** All a Heinzel may use, in every one of its jobs. */
export type Access = HeinzelJobs["access"];
export type May = Access["may"][number];
/** Where one kind of data comes from here: who gives it, who else is connected but not read, and what is wrong. */
export type Source = HeinzelJobs["sources"][number];
export type DataKind = Extract<May, { kind: "read" }>["data"];
export type JobView = HeinzelJobs["jobs"][number];
export type HeinzelJob = JobView["job"];
export type JobWhen = HeinzelJob["when"];
export type Weekday = JobWhen["days"][number];
export type Tell = HeinzelJob["tell"];
export type Thinking = NonNullable<HeinzelJob["thinking"]>;
export type JobRun = Full<Schemas["JobRun"]>;

export const WEEKDAYS: readonly Weekday[] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
/** The kinds of data in the order they are shown: what everybody has comes first. */
export const DATA_KINDS: readonly DataKind[] = ["mail", "calendar", "work-items", "documents", "messages"];

/** As long as the words for what a Heinzel is there for may be: `MAX_ROLE` in `_job_models.py`. */
export const MAX_ROLE = 2000;
