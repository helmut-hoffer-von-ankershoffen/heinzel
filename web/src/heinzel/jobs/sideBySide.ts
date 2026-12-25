// Two versions of a job's words, for a person who says yes to the new one: which words are new, and which are gone.

export type Piece = { words: string; only: boolean };

/** Each word with the space before it, cut where a word ends: a model's text may hold thousands of spaces in a row. */
const wordsOf = (text: string): string[] => (text.trim() ? text.trimEnd().split(/(?<=\S)(?=\s)/) : []);

/** Neighbours of one kind together, so that a whole new sentence is one mark; the space before it is not marked. */
function pieces(words: readonly string[], kept: ReadonlySet<number>): Piece[] {
  const found: Piece[] = [];
  words.forEach((word, index) => {
    const only = !kept.has(index);
    const last = found.at(-1);
    if (last?.only === only) {
      last.words += word;
      return;
    }
    const words = only ? word.trimStart() : word;
    const space = word.slice(0, word.length - words.length);
    if (space && last) last.words += space;
    else if (space) found.push({ words: space, only: false });
    found.push({ words, only });
  });
  return found;
}

/** Both texts with the words marked that stand in only one of them; null when they are two texts, not two versions. */
export function sideBySide(was: string, now: string): { was: Piece[]; now: Piece[] } | null {
  const [old, fresh] = [wordsOf(was), wordsOf(now)];
  const same = (a: number, b: number) => old[a]?.trim() === fresh[b]?.trim();
  // The longest row of words both have, counted from the end.
  const rows = Array.from({ length: old.length + 1 }, () => new Uint16Array(fresh.length + 1));
  const at = (a: number, b: number) => rows[a]?.[b] ?? 0;
  for (let a = old.length - 1; a >= 0; a--)
    for (let b = fresh.length - 1; b >= 0; b--)
      (rows[a] as Uint16Array)[b] = same(a, b) ? at(a + 1, b + 1) + 1 : Math.max(at(a + 1, b), at(a, b + 1));
  if (at(0, 0) * 2 < Math.max(old.length, fresh.length)) return null;
  const [inOld, inFresh] = [new Set<number>(), new Set<number>()];
  for (let a = 0, b = 0; a < old.length && b < fresh.length; ) {
    if (same(a, b)) {
      inOld.add(a++);
      inFresh.add(b++);
    } else if (at(a + 1, b) >= at(a, b + 1)) a++;
    else b++;
  }
  return { was: pieces(old, inOld), now: pieces(fresh, inFresh) };
}
