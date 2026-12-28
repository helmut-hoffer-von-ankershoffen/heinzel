// What a skill's list and page say in words (ADR 0237).
import { together } from "@/heinzel/jobs/when";
import { type MessageKey, t } from "@/i18n";
import type { Skill, SkillRow } from "./queries";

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
