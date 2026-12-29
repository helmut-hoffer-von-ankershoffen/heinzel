// What a skill's list and page say in words (ADR 0237).
import { together } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { type MessageKey, t } from "@/i18n";
import { addDays, dayKey } from "@/layout/agendaModel";
import { knownZone } from "@/lib/zoneTime";
import type { Skill, SkillRow, SkillVersion } from "./queries";

export const skillPath = (name: string): string => `/heinzel/skill/${encodeURIComponent(name)}`;
export const SKILLS = "/heinzel/skills";

/** `water-the-plants` as people read it, as `title_of` in `_skill_text.py` does. */
export const titled = (name: string): string => {
  const words = name.replaceAll("-", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
};

const known = (key: string): key is MessageKey => t(key as MessageKey) !== undefined;

export const needsWords = (needs: readonly SkillRow["needs"][number][]): string =>
  together(needs.map((need) => t(`skills.need.${need}`)));

/** How often it was used and how that went, in one line. */
export function usedWords({ times, well, wrong }: Pick<SkillRow, "times" | "well" | "wrong">): string {
  if (times === 0) return t("skills.never");
  return [
    t(times === 1 ? "skills.times.one" : "skills.times.other", { count: times }),
    well > 0 && t("skills.well", { count: well }),
    wrong > 0 && t("skills.wrong", { count: wrong }),
  ]
    .filter(Boolean)
    .join(" · ");
}

/** What happened in a version; a word this app does not know yet shows as it is. */
export const didWords = (what: string): string => {
  const key = `skills.did.${what}`;
  return known(key) ? t(key) : what;
};

/** Who wrote something: a Heinzel by its name, or you. */
export const writer = (by: Skill["by"]): string => (by.heinzel ? by.name : t("skills.you"));

/** What leads to the place a version came from: said by the person, or only where it came up, as in a run. */
export const placeWords = ({ yours }: Partial<SkillVersion>, said: "skills.said.here" | "skills.said.page"): string =>
  t(yours ? said : "skills.said.from");

const weekday = new Intl.DateTimeFormat("en-GB", { weekday: "long", timeZone: "UTC" });
const date = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", timeZone: "UTC" });

/** "today", "yesterday", "on Monday", "on 4 March", in `zone`: the day alone, for a line with little room. */
export function dayWords(iso: string, zone: string | undefined, now: Date = new Date()): string {
  const own = knownZone(zone) ? (zone ?? null) : null;
  const [key, today] = [dayKey(iso, own), dayKey(now, own)];
  if (key === today) return t("skills.day.today");
  if (key === addDays(today, -1)) return t("skills.day.yesterday");
  const format = key > addDays(today, -7) && key < today ? weekday : date;
  return t("skills.day.on", { day: format.format(new Date(`${key}T12:00:00Z`)) });
}

/** What brings a skill that is only read here. */
export const comesWords = (from: string): string =>
  from === "personal" ? t("skills.personal") : t("skills.with", { name: seen(from) });

/** Whose idea a version was, and whether it had a yes; empty where hz did not note it, for nothing is guessed. */
export function ideaWords({ how, yes, by }: Pick<SkillVersion, "by"> & Partial<SkillVersion>): string {
  if (how === "asked") return t(yes ? "skills.idea.askedYes" : "skills.idea.asked");
  if (how === "own" && by.heinzel) return t(yes ? "skills.idea.ownYes" : "skills.idea.own", { name: seen(by.name) });
  return how === "night" ? t("skills.idea.night") : "";
}
