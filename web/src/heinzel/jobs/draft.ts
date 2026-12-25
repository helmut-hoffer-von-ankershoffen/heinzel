// The form's own text of a job: what the person typed, also while it is not yet a job. `jobOf` makes the job hz is asked
// for, `problemsOf` says what a step still misses. Kept for this tab, so that a reload keeps it.
import { t } from "@/i18n";
import { DATA_KINDS, DATES, type DataKind, type HeinzelJob, type Tell, type Weekday } from "./types";
import { asLine, readWords } from "./words";

export type DraftCommand = {
  key: string;
  says: string;
  line: string;
  reading: string;
  codes: string;
  keep: string;
  timeout: number;
};
export type DraftFolder = { key: string; folder: string; commands: DraftCommand[] };
export type How = "times" | "every" | "asked";
export type Draft = {
  job_id: string;
  title: string;
  task: string;
  how: How;
  times: string[];
  days: Weekday[];
  every: string;
  tell: Tell;
  minutes: number;
  folders: DraftFolder[];
  reads: DataKind[];
};

export const emptyCommand = (): DraftCommand => ({
  key: crypto.randomUUID(),
  says: "",
  line: "",
  reading: "",
  codes: "0",
  keep: "",
  timeout: 60,
});
export const emptyFolder = (): DraftFolder => ({ key: crypto.randomUUID(), folder: "~/", commands: [emptyCommand()] });

export const emptyDraft = (): Draft => ({
  job_id: crypto.randomUUID(),
  title: "",
  task: "",
  how: "times",
  times: ["08:00"],
  days: [],
  every: "30",
  tell: "needs-you",
  minutes: 5,
  folders: [],
  reads: [],
});

/** Three jobs to start from, everyday life first: they fill the form in, and every step still shows what they chose. */
export const EXAMPLES = ["day", "talks", "blog"] as const;
const WORKDAYS: Weekday[] = ["mon", "tue", "wed", "thu", "fri"];

/** The examples a Heinzel can really do here: none that reads what no job can read yet. */
export const examplesFor = (readable: readonly DataKind[]) =>
  EXAMPLES.filter((example) => exampleOf(example, emptyDraft()).reads.every((kind) => readable.includes(kind)));

export function exampleOf(example: (typeof EXAMPLES)[number], draft: Draft): Draft {
  const start: Draft = {
    ...draft,
    title: t(`jobs.example.${example}`),
    task: t(`jobs.example.${example}.task`),
    how: "times",
  };
  if (example === "day") return { ...start, times: ["07:00"], days: WORKDAYS, reads: ["calendar"] };
  if (example === "talks") return { ...start, times: ["08:00"], days: ["mon"], reads: ["work-items", "calendar"] };
  const page = { ...emptyCommand(), says: t("jobs.example.blog.says"), line: "curl --head https://blog.example/" };
  return { ...start, times: ["07:25"], days: [], folders: [{ ...emptyFolder(), folder: "~/blog", commands: [page] }] };
}

/** The form filled in with a job there is. */
export function draftOf(job: HeinzelJob): Draft {
  const { times, days, every_minutes: every } = job.when;
  const plain = emptyDraft();
  return {
    ...plain,
    job_id: job.job_id,
    title: job.title,
    task: job.task,
    how: every !== null ? "every" : times.length ? "times" : "asked",
    times: times.length ? times : plain.times,
    days,
    every: String(every ?? plain.every),
    tell: job.tell,
    minutes: job.minutes,
    folders: job.may.flatMap((may) =>
      may.kind === "commands"
        ? [
            {
              key: crypto.randomUUID(),
              folder: may.folder,
              commands: may.commands.map((command) => ({
                key: crypto.randomUUID(),
                says: command.says,
                line: asLine(command.argv),
                reading: command.reading,
                codes: command.codes.join(", "),
                keep: command.keep.join(", "),
                timeout: command.timeout_seconds,
              })),
            },
          ]
        : [],
    ),
    reads: job.may.flatMap((may) => (may.kind === "read" ? [may.data] : [])),
  };
}

/** The parts of a list a person typed: commas or spaces part exit codes, only commas part names. */
const parts = (text: string, by: RegExp) =>
  text
    .split(by)
    .map((part) => part.trim())
    .filter(Boolean);
export const codesOf = (text: string): number[] => [...new Set(parts(text, /[,\s]+/).map(Number))];
export const keepOf = (text: string): string[] => [...new Set(parts(text, /,/))];

/** The job as the person wrote it; only once no step has a problem. */
export const jobOf = (draft: Draft): HeinzelJob => ({
  job_id: draft.job_id,
  title: draft.title.trim(),
  task: draft.task.trim(),
  when: {
    times: draft.how === "times" ? [...draft.times].sort() : [],
    days: draft.how === "times" && draft.days.length < 7 ? draft.days : [],
    every_minutes: draft.how === "every" ? Number(draft.every) : null,
  },
  may: [
    ...draft.folders.map(({ folder, commands }) => ({
      kind: "commands" as const,
      folder: folder.trim(),
      commands: commands.map((command) => ({
        says: command.says.trim(),
        argv: readWords(command.line).words,
        reading: command.reading.trim(),
        timeout_seconds: command.timeout,
        codes: codesOf(command.codes),
        keep: keepOf(command.keep),
      })),
    })),
    ...DATA_KINDS.filter((kind) => draft.reads.includes(kind)).map((data) => ({ kind: "read" as const, data })),
  ],
  tell: draft.tell,
  minutes: draft.minutes,
});

/** What is wrong with a command's line, in a sentence; null when hz can read it. */
export function lineProblem(line: string): string | null {
  if (!line.trim()) return t("jobs.form.needLine");
  const { words, problem } = readWords(line);
  if (problem) return t(`jobs.form.line.${problem}`);
  // hz looks a program up by its name, so it never runs one that somebody put into the folder.
  if (words[0]?.includes("/")) return t("jobs.form.line.folder", { word: words[0] });
  if (words.length > 40) return t("jobs.form.line.long");
  const inside = words.find((word) => DATES.some((date) => word.includes(date) && word !== date));
  return inside ? t("jobs.form.line.date", { word: inside }) : null;
}

const code = (value: number) => Number.isInteger(value) && value >= 0 && value <= 255;
const keyPath = /^[^.]+(\.[^.]+)*$/;

function commandProblems({ key, says, line, codes, keep }: DraftCommand): Record<string, string> {
  const wrong = lineProblem(line);
  const numbers = codesOf(codes);
  return {
    ...(says.trim() ? {} : { [`${key}:says`]: t("jobs.form.needSays") }),
    ...(wrong ? { [`${key}:line`]: wrong } : {}),
    ...(numbers.length > 0 && numbers.length <= 8 && numbers.every(code)
      ? {}
      : { [`${key}:codes`]: t("jobs.form.badCodes") }),
    ...(keepOf(keep).every((part) => keyPath.test(part)) ? {} : { [`${key}:keep`]: t("jobs.form.badKeep") }),
  };
}

function whenProblems({ how, times, every }: Draft): Record<string, string> {
  if (how === "every") {
    const minutes = Number(every);
    return Number.isInteger(minutes) && minutes >= 5 && minutes <= 1440 ? {} : { every: t("jobs.form.badEvery") };
  }
  if (how === "asked") return {};
  if (times.length === 0 || times.some((time) => !/^\d\d:\d\d$/.test(time))) return { times: t("jobs.form.needTime") };
  return new Set(times).size === times.length ? {} : { times: t("jobs.form.sameTime") };
}

function folderProblem(folder: string): string | null {
  const path = folder.trim();
  if (!/^(~\/|\/)/.test(path)) return t("jobs.form.badFolder");
  return /^(~\/|\/)[/.]*$/.test(path) ? t("jobs.form.wholeFolder") : null;
}

/** What one step still needs, by the field that needs it, in the order of the screen. */
export function problemsOf(draft: Draft, step: number): Record<string, string> {
  if (step === 0)
    return {
      ...(draft.title.trim() ? {} : { title: t("jobs.form.needTitle") }),
      ...(draft.task.trim() ? {} : { task: t("jobs.form.needTask") }),
    };
  if (step === 1) return whenProblems(draft);
  if (step === 2)
    return Object.assign(
      {},
      ...draft.folders.map(({ key, folder, commands }) => {
        const wrong = folderProblem(folder);
        return Object.assign(wrong ? { [`${key}:folder`]: wrong } : {}, ...commands.map(commandProblems));
      }),
    );
  return {};
}

export type Kept = { draft: Draft; step: number };
const place = (sessionId: string, jobId: string | null) => `hz.job-draft.${sessionId}.${jobId ?? "new"}`;

export function keptDraft(sessionId: string, jobId: string | null): Kept | null {
  try {
    const kept = JSON.parse(sessionStorage.getItem(place(sessionId, jobId)) ?? "null") as Kept | null;
    // Written by an earlier page of this tab; one with other fields is not this form's any more.
    const fields = Object.keys(emptyDraft());
    return kept && fields.every((field) => field in kept.draft) ? kept : null;
  } catch {
    return null;
  }
}

export function keepDraft(sessionId: string, jobId: string | null, kept: Kept | null): void {
  try {
    if (kept) sessionStorage.setItem(place(sessionId, jobId), JSON.stringify(kept));
    else sessionStorage.removeItem(place(sessionId, jobId));
  } catch {
    // Without storage a reload starts anew.
  }
}
