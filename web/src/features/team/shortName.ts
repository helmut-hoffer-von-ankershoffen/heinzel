import { useConfig } from "@/api/queries";

export const TEAM_SHORT_NAME_KEY = "team.short_name";
const graphemes = new Intl.Segmenter(undefined, { granularity: "grapheme" });

/** Keep short single words and take the initials of up to four words without splitting accented letters. */
export function suggestTeamShortName(name: string): string {
  const words = name.split(/[\s\p{Pd}]+/u).filter((word) => /[\p{L}\p{N}]/u.test(word));
  const first = words[0];
  if (!first) return "";
  if (words.length === 1)
    return Array.from(graphemes.segment(first), ({ segment }) => segment)
      .slice(0, 8)
      .join("");
  return words
    .slice(0, 4)
    .map((word) => {
      const initial = word.search(/[\p{L}\p{N}]/u);
      return graphemes.segment(word).containing(initial)?.segment.toUpperCase();
    })
    .join("");
}

/** The display label and its editable override. A draft full name can supply the suggestion during setup. */
export function useTeamShortName(draftName?: string) {
  const { data } = useConfig();
  const name = data?.settings.find((setting) => setting.section === "team" && setting.key === "name")?.value;
  const setting = data?.settings.find(({ section, key }) => `${section}.${key}` === TEAM_SHORT_NAME_KEY);
  const override = typeof setting?.value === "string" ? setting.value : "";
  const suggestion = suggestTeamShortName(draftName ?? (typeof name === "string" ? name : ""));
  return { value: override || suggestion, override, suggestion, source: setting?.source };
}
