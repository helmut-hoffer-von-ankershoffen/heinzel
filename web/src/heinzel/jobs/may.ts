// What a job may do, sorted for reading: against the job as it is approved today, new first, then what stays, then what
// goes. hz sends both texts; nothing here decides what is allowed.
import type { DataKind, HeinzelJob, JobCommand, MayCommands } from "./types";

export type Standing = "new" | "changed" | "kept";
export type CommandEntry = { command: JobCommand; standing: Standing };
export type MayGroup =
  | { kind: "commands"; key: string; folder: string; commands: CommandEntry[] }
  | { kind: "read"; key: string; data: DataKind; standing: Standing };

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const words = (command: JobCommand) => JSON.stringify(command.argv);

const inFolder = (job: HeinzelJob | null, folder: string): JobCommand[] =>
  (job?.may ?? [])
    .filter((may): may is MayCommands => may.kind === "commands" && may.folder === folder)
    .flatMap((may) => may.commands);

function standingOf(command: JobCommand, before: JobCommand[]): Standing {
  if (before.some((old) => same(old, command))) return "kept";
  return before.some((old) => words(old) === words(command)) ? "changed" : "new";
}

/** `job.may` in two parts: what a yes would add or change, and what is allowed already. */
export function sorted(job: HeinzelJob, approved: HeinzelJob | null): { fresh: MayGroup[]; kept: MayGroup[] } {
  const fresh: MayGroup[] = [];
  const kept: MayGroup[] = [];
  job.may.forEach((may, index) => {
    const key = `${index}:${may.kind}`;
    if (may.kind === "read") {
      const known = approved?.may.some((old) => old.kind === "read" && old.data === may.data);
      (known ? kept : fresh).push({ ...may, key, standing: known ? "kept" : "new" });
      return;
    }
    const before = inFolder(approved, may.folder);
    const all = may.commands.map((command) => ({ command, standing: standingOf(command, before) }));
    const group = { kind: "commands", key, folder: may.folder } as const;
    const added = all.filter((entry) => entry.standing !== "kept");
    const stays = all.filter((entry) => entry.standing === "kept");
    if (added.length) fresh.push({ ...group, commands: added });
    if (stays.length) kept.push({ ...group, commands: stays });
  });
  return { fresh, kept };
}

/** What the approved job may do today and the new text no longer names. */
export function dropped(job: HeinzelJob, approved: HeinzelJob | null): MayGroup[] {
  return (approved?.may ?? []).flatMap((may, index): MayGroup[] => {
    const key = `${index}:${may.kind}`;
    if (may.kind === "read")
      return job.may.some((now) => now.kind === "read" && now.data === may.data)
        ? []
        : [{ ...may, key, standing: "kept" }];
    const now = new Set(inFolder(job, may.folder).map(words));
    const gone = may.commands.filter((command) => !now.has(words(command)));
    return gone.length
      ? [
          {
            kind: "commands",
            key,
            folder: may.folder,
            commands: gone.map((command) => ({ command, standing: "kept" })),
          },
        ]
      : [];
  });
}

/** Whether a yes would let it do something it may not do today. */
export const addsFreedom = (job: HeinzelJob, approved: HeinzelJob): boolean =>
  sorted(job, approved).fresh.some(
    (group) => group.kind === "read" || group.commands.some((entry) => entry.standing === "new"),
  );
