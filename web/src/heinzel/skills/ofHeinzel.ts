// What the skills are to one Heinzel (ADR 0237): which it can use, whose they are, what waits, and what is new. Whose a
// skill is, version 1 says: an edit moves none. Heinzels are told apart by their ids, for two can have one name.
import type { HeinzelAsk } from "@/heinzel/jobs/types";
import { seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";
import type { HeinzelSkills, SkillRow, SkillUser, SkillVersion } from "./queries";
import { dayWords, titled } from "./words";

/** So long something is new, and so long a change is worth a word. */
const FRESH = 7 * 24 * 60 * 60_000;
export const fresh = (at: string | null | undefined, now: number = Date.now()): at is string =>
  Boolean(at) && now - Date.parse(at ?? "") < FRESH;

export const userOf = (skill: SkillRow, sessionId: string): SkillUser | undefined =>
  skill.users.find((one) => one.heinzel === sessionId);

/** Who made it; null when hz doesn't say. The writer of a later version is not its maker. */
export const makerOf = (skill: SkillRow): SkillRow["by"] | null =>
  skill.made?.by ?? (skill.version === 1 ? skill.by : null);

export type Group = "own" | "others" | "you" | "elsewhere" | "unknown";
export const GROUPS: readonly Group[] = ["own", "others", "you", "elsewhere", "unknown"];

export function groupOf(skill: SkillRow, sessionId: string): Group {
  if (skill.comes_with || skill.source) return "elsewhere";
  const maker = makerOf(skill);
  if (!maker) return "unknown";
  if (!maker.heinzel) return "you";
  return maker.heinzel === sessionId ? "own" : "others";
}

/** The newest change first. */
export const byChange = (one: SkillRow, other: SkillRow): number =>
  Date.parse(other.at ?? "") - Date.parse(one.at ?? "") ||
  Number(Boolean(other.at)) - Number(Boolean(one.at)) ||
  one.title.localeCompare(other.title);

/** A card in the chat, or a folder nobody said yes to. */
export type Waiting = { name: string; title: string; did: "new" | "change" | "retire" | "folder" };

/** What waits for a yes: a skill with a card and a folder of the same name is one, and its card has the answer. */
export function waitingOf(skills: readonly SkillRow[], asks: readonly HeinzelAsk[]): Waiting[] {
  const cards = asks.flatMap(({ state, skill }) =>
    state === "open" && skill ? [{ name: skill.name, title: titled(skill.name), did: skill.did }] : [],
  );
  const folders = skills
    .filter(({ state, name }) => state === "waits" && !cards.some((card) => card.name === name))
    .map(({ name, title }) => ({ name, title, did: "folder" as const }));
  return [...cards, ...folders];
}

/** What it can go by now: said yes to, and not switched off for it. */
export const usableOf = (skills: readonly SkillRow[], sessionId: string): SkillRow[] =>
  skills.filter((skill) => skill.state === "on" && !userOf(skill, sessionId)?.off);

const NEWEST = {
  new: ["skills.row.new", "skills.of.new"],
  changed: ["skills.of.changedIt", "skills.of.changed"],
} as const;

/** The newest of these that a Heinzel wrote in the last days, in words; empty without one. A line with only one skill
 * has named it already. */
function latest(
  what: keyof typeof NEWEST,
  skills: readonly SkillRow[],
  versionOf: (skill: SkillRow) => Told | null,
  zone: string | undefined,
): string {
  const [first] = skills
    .flatMap((skill) => {
      const version = versionOf(skill);
      return version?.by.heinzel && fresh(version.at) ? [{ skill, at: version.at }] : [];
    })
    .sort((one, other) => Date.parse(other.at) - Date.parse(one.at));
  if (!first) return "";
  const [alone, named] = NEWEST[what];
  return t(skills.length === 1 ? alone : named, { when: dayWords(first.at, zone), skill: seen(first.skill.title) });
}

/** A version as far as hz tells it: an older one knows who wrote it and when, and no more. */
export type Told = Pick<SkillVersion, "by" | "at"> & Partial<SkillVersion>;
/** Version 1; an older hz tells it only while it is the one that counts. */
export const madeOf = (skill: SkillRow): Told | null =>
  skill.made ?? (skill.version === 1 && skill.at ? { by: skill.by, at: skill.at } : null);
/** The version that counts, when it is a later one. */
export const changedOf = (skill: SkillRow): Told | null =>
  skill.version === 1 ? null : (skill.now ?? (skill.at ? { by: skill.by, at: skill.at } : null));

/** The closed line: how many it can use, and at most one thing that is worth a look. */
export function closedWords(
  { skills }: Pick<HeinzelSkills, "skills">,
  { sessionId, name, asks }: { sessionId: string; name: string; asks: readonly HeinzelAsk[] },
  zone: string | undefined,
): string {
  const there = skills.some(({ state }) => state === "on");
  const usable = usableOf(skills, sessionId);
  const [first] = usable;
  const own = usable.filter((skill) => groupOf(skill, sessionId) === "own").length;
  const says = !there
    ? t("skills.of.none", { name })
    : !first
      ? t("skills.of.off", { name })
      : usable.length === 1
        ? t("skills.of.one", { name, skill: seen(first.title) })
        : t(own > 0 ? "skills.of.wrote" : "skills.of.more", { name, count: usable.length, own });
  const waits = waitingOf(skills, asks).length;
  const ending =
    waits > 0
      ? t(waits === 1 ? "skills.of.waits.one" : "skills.of.waits.more", { count: waits })
      : latest("new", usable, madeOf, zone) || latest("changed", usable, changedOf, zone);
  return [says, ending].filter(Boolean).join(" · ");
}
