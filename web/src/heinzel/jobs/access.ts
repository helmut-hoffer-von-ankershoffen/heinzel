// What a Heinzel may use, in plain words (ADR 0194): one line for each kind of data or folder, and what is new in a
// question. The words are hz's own; a folder stands as the path hz runs in.
import type { SchemaJobSource } from "@/api/client";
import { t } from "@/i18n";
import { displayName } from "@/layout/settingsSections";
import { covers, type MayTools, nameOfPlace, placeWords } from "./places";
import type { Access, DataKind, May } from "./types";
import { seen, shortFolder } from "./words";

/** What tells one entry from another: a kind of data, a folder with whether it only rehearses there, or a place with what it does there. */
export const nameOf = (may: May): string =>
  may.kind === "read"
    ? may.data
    : may.kind === "folder"
      ? `${may.folder}${may.rehearsal ? " (rehearsal)" : ""}`
      : nameOfPlace(may);

export const holds = ({ may }: Access, one: May): boolean =>
  may.some((each) =>
    each.kind === "tools" && one.kind === "tools"
      ? covers(each, one)
      : nameOf(each) === nameOf(one) && (answers(each) || !answers(one)),
  );

/** Whether it also writes answers to the mail it reads. */
export const answers = (may: May): boolean => may.kind === "read" && may.answers;

/** The entry that reads one kind of data and does nothing else with it. */
export const reading = (data: DataKind): May => ({ kind: "read", data, answers: false });

/** "Reads your mail". */
export const accessWords = (may: May, home?: string): string =>
  may.kind === "read"
    ? t(answers(may) ? "jobs.access.answers" : `jobs.access.${may.data}`)
    : may.kind === "folder"
      ? t(may.rehearsal ? "jobs.access.rehearsal" : "jobs.access.folder", {
          folder: seen(shortFolder(may.folder, home)),
        })
      : placeWords(may);

/** Whose data a yes covers: every account, or every connector where each has only one, also while one can't be read. */
export const readFrom = (source: Partial<SchemaJobSource> | null | undefined): string[] =>
  source?.accounts?.length
    ? source.accounts.map(seen)
    : source?.provider
      ? [source.provider, ...(source.beside ?? [])].map((name) => seen(displayName(name)))
      : [];

/** Everything on it is data, and nothing but reading. */
export const onlyReads = ({ may }: Access): boolean =>
  may.length > 0 && may.every((one) => one.kind === "read" && !answers(one));

/** The entry `access` has for the same place as `one`, whatever it lets the Heinzel do there. */
export const placeIn = (access: Access | undefined, one: MayTools): MayTools | undefined =>
  access?.may.find((each): each is MayTools => each.kind === "tools" && each.place === one.place);

/** Whether a place stays, only asked for anew: it is one line under "New" that says why, and none under "No longer". */
const anew = (next: Access, one: May): boolean => {
  const same = one.kind === "tools" ? placeIn(next, one) : undefined;
  return same !== undefined && one.kind === "tools" && (same.changes || !one.changes);
};

/** What a yes would add, what stays, and what the Heinzel would lose. */
export const changeOf = (next: Access, has: Access) => ({
  added: next.may.filter((one) => !holds(has, one)),
  kept: next.may.filter((one) => holds(has, one)),
  lost: has.may.filter((one) => !holds(next, one) && !anew(next, one)),
});
