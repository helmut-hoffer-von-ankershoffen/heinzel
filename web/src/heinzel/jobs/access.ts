// What a Heinzel may use, in plain words (ADR 0194): one line for each kind of data or folder, and what is new in a
// question. The words are hz's own; a folder stands as the path hz runs in.
import { t } from "@/i18n";
import type { Access, May } from "./types";
import { seen, shortFolder } from "./words";

/** What tells one entry from another: a kind of data, or a folder. */
export const nameOf = (may: May): string => (may.kind === "read" ? may.data : may.folder);

export const holds = ({ may }: Access, one: May): boolean => may.some((each) => nameOf(each) === nameOf(one));

/** "Reads your mail". */
export const accessWords = (may: May, home?: string): string =>
  may.kind === "read"
    ? t(`jobs.access.${may.data}`)
    : t("jobs.access.folder", { folder: seen(shortFolder(may.folder, home)) });

/** Everything on it is data, and nothing but reading. */
export const onlyReads = ({ may }: Access): boolean => may.length > 0 && may.every(({ kind }) => kind === "read");

/** What a yes would add, what stays, and what the Heinzel would lose. */
export const changeOf = (next: Access, has: Access) => ({
  added: next.may.filter((one) => !holds(has, one)),
  kept: next.may.filter((one) => holds(has, one)),
  lost: has.may.filter((one) => !holds(next, one)),
});
