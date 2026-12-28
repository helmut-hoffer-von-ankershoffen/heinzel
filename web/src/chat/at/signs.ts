// What a person points at with an "@" (ADR 0232). In the field it is plain text, `@offer.pdf`; beside the text stands
// where each one begins and what it is. A name that nobody chose from the list has no such entry and is only text.
import type { SchemaPointed, SchemaPointRow } from "@/api/client";

export type PointKind = SchemaPointRow["kind"];
/** One chosen thing in the text of the field. `start`: where its "@" stands, as JavaScript counts. */
export type Sign = { ref: string; kind: PointKind; name: string; start: number };

export const NO_SIGNS: Sign[] = [];
const KINDS: ReadonlySet<unknown> = new Set<PointKind>(["file", "folder", "note", "heinzel", "connector"]);
/** No name anybody looks for is longer; after that the text goes on without a list. */
const LONGEST = 60;
/** What may stand before an "@" that opens the list: an address such as ada@example.com never does. */
const BEFORE = /[\s([{"'„“”«‚‘/]/;

export const endOf = (sign: Sign): number => sign.start + sign.name.length + 1;
const stands = (text: string, sign: Sign): boolean => text.slice(sign.start, endOf(sign)) === `@${sign.name}`;

/** The signs after the text became another one: those behind the change move along, one that was cut into is gone. */
export function moved(before: string, after: string, signs: Sign[]): Sign[] {
  if (!signs.length || before === after) return signs;
  const most = Math.min(before.length, after.length);
  let same = 0;
  while (same < most && before[same] === after[same]) same += 1;
  let tail = 0;
  while (tail < most - same && before.at(-1 - tail) === after.at(-1 - tail)) tail += 1;
  const by = after.length - before.length;
  return signs.flatMap((sign) => {
    if (endOf(sign) <= same) return [sign];
    const later = { ...sign, start: sign.start + by };
    if (sign.start >= before.length - tail) return [later];
    // The same letters on both sides of a change can be counted to either of them: what stands there decides.
    return stands(after, sign) ? [sign] : later.start >= 0 && stands(after, later) ? [later] : [];
  });
}

/** What is still true of kept signs, in the order they stand in the text. */
export const standing = (text: string, signs: Sign[]): Sign[] => {
  let end = 0;
  return signs
    .filter((sign) => stands(text, sign))
    .toSorted((a, b) => a.start - b.start)
    .filter((sign) => {
      if (sign.start < end) return false;
      end = endOf(sign);
      return true;
    });
};

/** What stands behind the "@" the cursor is in, and where that "@" is; null when it is in none. */
export function wordAt(text: string, cursor: number, signs: Sign[]): { at: number; words: string } | null {
  const at = text.lastIndexOf("@", cursor - 1);
  if (at < 0 || cursor - at > LONGEST || (at > 0 && !BEFORE.test(text[at - 1] ?? ""))) return null;
  const words = text.slice(at + 1, cursor);
  if (/(?:^\s)|\n/.test(words) || signs.some((sign) => sign.start === at)) return null;
  return { at, words };
}

const characters = (text: string) => [...text].length;
/** What goes out beside the message; hz counts characters, not halves of an emoji. */
export const pointedIn = (text: string, signs: Sign[]): { pointed?: SchemaPointed[] } => {
  const pointed = standing(text, signs).map(({ ref, kind, name, start }) => ({
    ref,
    kind,
    name,
    at: characters(text.slice(0, start)),
  }));
  return pointed.length ? { pointed } : {};
};

/** The signs of a message as hz has it. */
export function signsOf(text: string, pointed: SchemaPointed[] | null | undefined): Sign[] {
  if (!pointed?.length) return NO_SIGNS;
  const all = [...text];
  return standing(
    text,
    pointed.map(({ ref, kind, name, at }) => ({ ref, kind, name, start: all.slice(0, at).join("").length })),
  );
}

export const areSigns = (value: unknown): value is Sign[] =>
  Array.isArray(value) &&
  value.every(
    (sign: Partial<Sign> | null) =>
      typeof sign?.ref === "string" &&
      typeof sign.name === "string" &&
      KINDS.has(sign.kind) &&
      Number.isInteger(sign.start),
  );
export const arePointed = (value: unknown): value is SchemaPointed[] =>
  Array.isArray(value) &&
  value.every(
    (each: Partial<SchemaPointed> | null) =>
      typeof each?.ref === "string" &&
      typeof each.name === "string" &&
      KINDS.has(each.kind) &&
      Number.isInteger(each.at),
  );
