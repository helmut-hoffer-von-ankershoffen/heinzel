// A place whose tools a Heinzel uses (ADR 0197): hz itself, a plugin, or an MCP server set up in Claude. It is one entry
// on a card, by its name, with whether it only looks or also prepares changes, which wait for a press.
import { t } from "@/i18n";
import type { May } from "./types";
import { seen } from "./words";

export type MayTools = Extract<May, { kind: "tools" }>;

/** What tells one from another: the same name with another program behind it, or with changes, is something else. */
export const nameOfPlace = ({ place, stamp, changes }: MayTools): string =>
  `${place} ${stamp}${changes ? " changes" : ""}`;

/** Whether a yes to `more` covers `less`: who may prepare changes there may look there, with the same tools. */
export const covers = (more: MayTools, less: MayTools): boolean =>
  more.place === less.place &&
  more.stamp === less.stamp &&
  (more.changes || !less.changes) &&
  less.known.every((tool) => more.known.includes(tool));

/** Whether that a tool only looks is the place's own word: hz and its plugins mark theirs, an MCP server says so. */
const ownWord = ({ place, looks }: MayTools): boolean => place.startsWith("mcp:") && looks.length > 0;

/** "Looks things up in Slack". */
export function placeWords(may: MayTools): string {
  const place = seen(may.name);
  if (!may.changes) return t(ownWord(may) ? "jobs.places.looks" : "jobs.places.looksOnly", { place });
  return t(may.looks.length > 0 ? "jobs.places.both" : "jobs.places.prepares", { place });
}

/** How many tools a card names at once; "What exactly" names all of them. */
const NAMED = 8;

/** "Slack says these only read: search, get page. hz can't check that."; null where hz knows it. */
export function wordOf(may: MayTools): string | null {
  if (!ownWord(may)) return null;
  const place = seen(may.name);
  const tools = may.looks.slice(0, NAMED).map(seen).join(", ");
  const count = may.looks.length - NAMED;
  return count > 0 ? t("jobs.places.ownWordMore", { place, tools, count }) : t("jobs.places.ownWord", { place, tools });
}

/** Why a place somebody said yes to needs another yes; null when it is new, or no such place. */
export function whyAgain(may: MayTools, before: MayTools | undefined): string | null {
  if (!before || (may.changes && !before.changes)) return null;
  return t(may.stamp === before.stamp ? "jobs.places.newTools" : "jobs.places.another");
}

/** What is asked for: hz fills in the rest, from what is there. */
export const placeAsk = (place: string, changes: boolean): MayTools => ({
  kind: "tools",
  place,
  changes,
  name: "",
  looks: [],
  prepares: [],
  stamp: "",
  behind: "",
  known: [],
});
