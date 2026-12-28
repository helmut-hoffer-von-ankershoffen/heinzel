// Layout only: measured content widths decide which footer controls fit. A viewport breakpoint cannot know that.
import { compareCodeUnits } from "@/lib/sort";
export type FooterMeasure = { id: string; width: number; priority: number; pinned?: boolean };

const present = (items: readonly FooterMeasure[]) =>
  items.filter((item) => Number.isFinite(item.width) && item.width > 0);
const size = (items: readonly FooterMeasure[], gap: number) => {
  const visible = present(items);
  return visible.reduce((total, item) => total + item.width, 0) + Math.max(0, visible.length - 1) * gap;
};

export function fitFooter(
  available: number,
  measured: readonly FooterMeasure[],
  gap: number,
  moreWidth: number,
): { visible: string[]; hidden: string[] } {
  const items = present(measured);
  if (size(items, gap) <= available) return { visible: items.map((item) => item.id), hidden: [] };
  const visible = items.filter((item) => item.pinned);
  const more = { id: "@more", width: moreWidth, priority: 0 };
  const byPriority = items
    .filter((item) => !item.pinned)
    .sort((left, right) => right.priority - left.priority || compareCodeUnits(left.id, right.id));
  for (const item of byPriority) {
    if (size([...visible, item, more], gap) <= available) visible.push(item);
  }
  const selected = new Set(visible.map((item) => item.id));
  return {
    visible: items.filter((item) => selected.has(item.id)).map((item) => item.id),
    hidden: items.filter((item) => !selected.has(item.id)).map((item) => item.id),
  };
}

/** A control that can say its name beside its icon: its widths with and without it, and whose word goes first. */
export type FooterWordMeasure = { id: string; expanded: number; compact: number; rank: number };

/**
 * The widths of a control with and without its word, from how it stands now. A button never gets narrower than `least`:
 * counted narrower while its word stands, the bar gave the room to another word, took it back, and so on without end.
 */
export function wordWidths(width: number, word: number, worded: boolean, least: number) {
  const compact = worded ? Math.max(least, width - word) : width;
  return { compact, expanded: worded ? width : compact + word };
}

/**
 * Which controls say their name beside their icon: by rank, each as long as every control still stands in the bar with
 * it. A word never costs another control its place.
 */
export function footerWidths(
  available: number,
  items: readonly FooterMeasure[],
  gap: number,
  words: readonly FooterWordMeasure[],
): { worded: string[]; items: FooterMeasure[] } {
  const compact = new Map(words.map((word) => [word.id, word.compact]));
  const shown = items.map((item) => ({ ...item, width: compact.get(item.id) ?? item.width }));
  const given = new Set<string>();
  const byRank = [...words].sort((left, right) => right.rank - left.rank || compareCodeUnits(left.id, right.id));
  for (const word of byRank) {
    const item = shown.find((candidate) => candidate.id === word.id);
    if (!item) continue;
    item.width = word.expanded;
    if (size(shown, gap) <= available) given.add(word.id);
    else item.width = word.compact;
  }
  return { worded: shown.filter((item) => given.has(item.id)).map((item) => item.id), items: shown };
}
