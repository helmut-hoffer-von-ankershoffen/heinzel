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

/** Take the word beside an icon away before moving a control to overflow. */
export function footerWidths(
  available: number,
  items: readonly FooterMeasure[],
  gap: number,
  worded: { id: string; expanded: number; compact: number } | null,
): { wordless: boolean; items: FooterMeasure[] } {
  if (!worded) return { wordless: false, items: [...items] };
  const expanded = items.map((item) => (item.id === worded.id ? { ...item, width: worded.expanded } : item));
  const wordless = size(expanded, gap) > available;
  return {
    wordless,
    items: wordless
      ? expanded.map((item) => (item.id === worded.id ? { ...item, width: worded.compact } : item))
      : expanded,
  };
}
