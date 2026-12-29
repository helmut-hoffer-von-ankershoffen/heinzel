// The rail's own time: as long as was said much, and a small step for a night or a quiet month. Pure numbers between 0
// (the first word) and 1 (now), so it can be drawn at any height and walked in both directions.
import type { SchemaChatSection } from "@/api/schema";

const MINUTE = 60_000;
const DAY = 24 * 60 * MINUTE;

export type Axis = {
  sections: readonly SchemaChatSection[];
  /** Where each section begins and ends. */
  tops: readonly number[];
  ends: readonly number[];
};

/** A burst counts by how much was said in it, but ten times as much is not ten times as long. */
const lengthOf = ({ count, kind }: SchemaChatSection) => (kind === "runs" ? 1 : 1 + Math.log2(1 + count));

function stepAfter(before: SchemaChatSection, next: SchemaChatSection): number {
  const quiet = Date.parse(next.at) - Date.parse(before.until);
  return quiet < 6 * 60 * MINUTE ? 0.4 : quiet < 3 * DAY ? 1 : 1.8;
}

export function axisOf(sections: readonly SchemaChatSection[]): Axis {
  const tops: number[] = [];
  const ends: number[] = [];
  let at = 0;
  sections.forEach((section, index) => {
    const before = sections[index - 1];
    if (before) at += stepAfter(before, section);
    tops.push(at);
    at += lengthOf(section);
    ends.push(at);
  });
  const whole = at || 1;
  return { sections, tops: tops.map((top) => top / whole), ends: ends.map((end) => end / whole) };
}

/** The last index whose value is not above `wanted`; the values grow. 0 when all are above it. */
export function lastUpTo(count: number, valueAt: (index: number) => number, wanted: number): number {
  let [low, high] = [0, count - 1];
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (valueAt(middle) <= wanted) low = middle;
    else high = middle - 1;
  }
  return low;
}

/** The section in which the message with this number stands; -1 when nothing was said yet. */
export function sectionAt({ sections }: Pick<Axis, "sections">, place: number): number {
  return sections.length ? lastUpTo(sections.length, (index) => sections[index]?.place ?? 0, place) : -1;
}

/** Where a message stands on the rail. */
export function yOf(axis: Axis, place: number): number {
  const index = sectionAt(axis, place);
  const section = axis.sections[index];
  if (!section) return 1;
  const [top = 0, end = 1] = [axis.tops[index], axis.ends[index]];
  const within = section.end > section.place ? (place - section.place) / (section.end - section.place) : 0;
  return top + Math.min(1, Math.max(0, within)) * (end - top);
}

/** What stands at `y`: the section, and the number of a message in it, which may lie between two. */
export function placeAt(axis: Axis, y: number): { index: number; place: number } {
  if (!axis.sections.length) return { index: -1, place: 0 };
  const index = lastUpTo(axis.sections.length, (at) => axis.tops[at] ?? 0, y);
  const section = axis.sections[index];
  if (!section) return { index: -1, place: 0 };
  const [top = 0, end = 1] = [axis.tops[index], axis.ends[index]];
  const within = end > top ? Math.min(1, Math.max(0, (y - top) / (end - top))) : 0;
  return { index, place: section.place + within * (section.end - section.place) };
}

/** The bars share the pixels: one for so many of them at least. */
const BAR = 3;

/** The bars as one path, `width` wide at the most, against the right edge; the more was said, the longer. */
export function bars(axis: Axis, height: number, width: number): string {
  const said = new Map<number, number>();
  const parts: string[] = [];
  const draw = (top: number, end: number, count: number) => {
    const long = Math.min(width, 2 + Math.log2(1 + count));
    parts.push(`M${width - long} ${top.toFixed(1)}h${long.toFixed(1)}v${(end - top).toFixed(1)}h-${long.toFixed(1)}z`);
  };
  axis.sections.forEach(({ count }, index) => {
    const [top, end] = [(axis.tops[index] ?? 0) * height, (axis.ends[index] ?? 0) * height];
    if (end - top >= BAR + 1) draw(top, end - 1, count);
    else {
      const slot = Math.floor(top / BAR);
      said.set(slot, (said.get(slot) ?? 0) + count);
    }
  });
  for (const [slot, count] of said) draw(slot * BAR, slot * BAR + BAR - 1, count);
  return parts.join("");
}

export type Mark = { y: number; words: string };

/** The names beside the rail while somebody looks for a place: months, or days in a short chat; never over each other. */
export function scale(axis: Axis, height: number, zone: string, room = 28): Mark[] {
  const first = axis.sections[0];
  const last = axis.sections.at(-1);
  if (!first || !last) return [];
  const months = Date.parse(last.at) - Date.parse(first.at) > 45 * DAY;
  const words = new Intl.DateTimeFormat(
    "en-GB",
    months ? { month: "short", year: "2-digit", timeZone: zone } : { weekday: "short", day: "numeric", timeZone: zone },
  );
  const marks: Mark[] = [];
  let before = "";
  let free = Number.POSITIVE_INFINITY;
  // From now backwards: the newest names are the ones that must not be missing.
  for (let index = axis.sections.length - 1; index >= 0; index--) {
    const said = words.format(new Date(axis.sections[index]?.at ?? 0));
    const older = axis.sections[index - 1];
    if (older && words.format(new Date(older.at)) === said) continue;
    const y = (axis.tops[index] ?? 0) * height;
    if (said !== before && y <= free - room) {
      marks.push({ y, words: said });
      free = y;
    }
    before = said;
  }
  return marks.reverse();
}
