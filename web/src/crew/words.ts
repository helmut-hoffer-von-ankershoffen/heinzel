import { t } from "@/i18n";

const list = new Intl.ListFormat("en-GB", { type: "conjunction" });
/** So many names are said; the others are counted. */
export const NAMED = 3;

/** "Nele, Bruno and Ida", or "Nele, Bruno, Ida and 9 more". */
export function namesOf(names: string[]): string {
  const more = names.length - NAMED;
  // One name more takes no more room than "1 more" does.
  if (more <= 1) return list.format(names);
  return list.format([...names.slice(0, NAMED), t("crew.more", { count: more })]);
}

/** A sentence of hz's own as a line of its own: a capital in front, a full stop behind. */
export const sentence = (words: string): string => {
  const said = words.trim();
  return said && `${said[0]?.toUpperCase()}${said.slice(1)}${/[.!?…]$/.test(said) ? "" : "."}`;
};
