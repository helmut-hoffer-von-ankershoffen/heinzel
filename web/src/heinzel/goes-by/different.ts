// What is different between two texts, line by line, with a little of what stayed around it.
export type Piece = { kind: "same" | "gone" | "new"; lines: string[] } | { kind: "left-out" };

const AROUND = 2;
/** Above this the lines are not matched one by one: all of the old ones, then all of the new ones. */
const MOST = 1_000_000;

type Line = { kind: "same" | "gone" | "new"; line: string };

/** The longest common run of lines stays, everything else is gone or new. */
function matched(before: readonly string[], after: readonly string[]): Line[] {
  const [rows, columns] = [before.length, after.length];
  const gone = before.map((line): Line => ({ kind: "gone", line }));
  const fresh = after.map((line): Line => ({ kind: "new", line }));
  if (rows * columns > MOST) return [...gone, ...fresh];
  const width = columns + 1;
  const best = new Uint32Array((rows + 1) * width);
  const at = (row: number, column: number) => best[row * width + column] ?? 0;
  for (let row = rows - 1; row >= 0; row--)
    for (let column = columns - 1; column >= 0; column--)
      best[row * width + column] =
        before[row] === after[column]
          ? at(row + 1, column + 1) + 1
          : Math.max(at(row + 1, column), at(row, column + 1));
  const found: Line[] = [];
  let [row, column] = [0, 0];
  while (row < rows && column < columns) {
    if (before[row] === after[column]) {
      found.push({ kind: "same", line: before[row] ?? "" });
      row++;
      column++;
    } else if (at(row + 1, column) >= at(row, column + 1)) found.push(gone[row++] as Line);
    else found.push(fresh[column++] as Line);
  }
  return [...found, ...gone.slice(row), ...fresh.slice(column)];
}

/** The changed lines in their order; empty when the texts are the same. */
export function different(before: string, after: string): Piece[] {
  if (before === after) return [];
  if (!before) return [{ kind: "new", lines: after.split("\n") }];
  const [old, now] = [before.split("\n"), after.split("\n")];
  let start = 0;
  while (start < old.length && start < now.length && old[start] === now[start]) start++;
  let end = 0;
  while (end < old.length - start && end < now.length - start && old.at(-1 - end) === now.at(-1 - end)) end++;
  const same = (lines: string[]) => lines.map((line): Line => ({ kind: "same", line }));
  const lines = [
    ...same(old.slice(0, start)),
    ...matched(old.slice(start, old.length - end), now.slice(start, now.length - end)),
    ...same(old.slice(old.length - end)),
  ];
  const near = lines.map((_, at) =>
    lines.slice(Math.max(0, at - AROUND), at + AROUND + 1).some(({ kind }) => kind !== "same"),
  );
  const pieces: Piece[] = [];
  lines.forEach(({ kind, line }, at) => {
    const last = pieces.at(-1);
    if (!near[at]) {
      if (last?.kind !== "left-out") pieces.push({ kind: "left-out" });
    } else if (last && last.kind !== "left-out" && last.kind === kind) last.lines.push(line);
    else pieces.push({ kind, lines: [line] });
  });
  return pieces;
}
