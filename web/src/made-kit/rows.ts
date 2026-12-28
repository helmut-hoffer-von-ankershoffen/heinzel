// Where a part of the kit gets its numbers from: data hz read, by name, or what the page says itself inside the part.
// A column is its place in a list and never a key, so a column called `__proto__` is only a column.
import { momentOf, numberOf } from "./words";

export type Cell = string | number | null;
export type Rows = { columns: string[]; rows: Cell[][] };
/** What hz read for a name. A failed one keeps the last rows it had. */
export type Named = Rows & { asOf: string; failed: boolean; why: string };

export const MOST_ROWS = 5000;
const MOST_COLUMNS = 30;
/** Of one cell, as hz itself cuts what a service sends. */
const MOST_LETTERS = 200;
const EMPTY: Rows = { columns: [], rows: [] };

const cell = (value: unknown): Cell => {
  if (value === null || value === undefined) return null;
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  const said = typeof value === "object" ? JSON.stringify(value) : String(value);
  return said.slice(0, MOST_LETTERS);
};

/** A list of records, as hz and most programs write a table. */
export function rowsOf(given: unknown): Rows {
  if (!Array.isArray(given)) return EMPTY;
  const kept = given.slice(0, MOST_ROWS);
  if (kept.every((row) => typeof row !== "object" || row === null))
    return { columns: ["value"], rows: kept.map((value) => [cell(value)]) };
  const columns: string[] = [];
  const known = new Set<string>();
  for (const row of kept)
    if (typeof row === "object" && row !== null)
      for (const name of Object.keys(row))
        if (!known.has(name) && columns.length < MOST_COLUMNS) {
          known.add(name);
          columns.push(name);
        }
  return {
    columns,
    rows: kept.map((row) =>
      columns.map((name) =>
        typeof row === "object" && row !== null && Object.hasOwn(row, name)
          ? cell((row as Record<string, unknown>)[name])
          : null,
      ),
    ),
  };
}

/** All data of a page by name. */
export function namedOf(given: unknown): Map<string, Named> {
  const all = new Map<string, Named>();
  if (typeof given !== "object" || given === null) return all;
  for (const [name, said] of Object.entries(given)) {
    if (typeof said !== "object" || said === null) continue;
    const { rows, as_of, state, failed_why } = said as Record<string, unknown>;
    all.set(name, {
      ...rowsOf(rows),
      asOf: typeof as_of === "string" ? as_of : "",
      failed: state === "failed",
      why: typeof failed_why === "string" ? failed_why : "",
    });
  }
  return all;
}

/** A cell as somebody typed it: a dash says that there is no value. */
const typed = (cell = ""): Cell => (/^(?:[-–—]|n\/a|k\. ?A\.)?$/i.test(cell) ? null : cell.slice(0, MOST_LETTERS));

const lineOf = (text: string) => text.replace(/\s+/g, " ").trim();

function fromTable(table: Element): Rows {
  const all = [...table.querySelectorAll("tr")].map((row) =>
    [...row.querySelectorAll("th, td")].slice(0, MOST_COLUMNS).map((one) => lineOf(one.textContent ?? "")),
  );
  const first = table.querySelector("tr");
  const headed = first !== null && first.querySelector("th") !== null && first.querySelector("td") === null;
  const width = Math.max(0, ...all.map((row) => row.length));
  const columns = headed ? (all.shift() ?? []) : [];
  while (columns.length < width) columns.push("");
  return { columns, rows: all.slice(0, MOST_ROWS).map((row) => columns.map((_, at) => typed(row[at]))) };
}

const parts = (line: string) =>
  line
    .replace(/^\||\|$/g, "")
    .split("|")
    .map(lineOf);

/** `Mon: 3`, or `Mon | 3 | 5` below a line of names, as people write a small table; also JSON. */
export function fromText(text: string): Rows {
  const said = text.trim();
  if (said.startsWith("[") || said.startsWith("{"))
    try {
      const read: unknown = JSON.parse(said);
      return rowsOf(Array.isArray(read) ? read : (read as { rows?: unknown }).rows);
    } catch {
      // Not JSON after all: read it as lines.
    }
  const lines = said
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line && !/^\|?[\s:|-]+\|?$/.test(line));
  if (lines.length === 0) return EMPTY;
  if (lines.every((line) => line.includes("|"))) {
    const all = lines.map(parts);
    const width = Math.min(MOST_COLUMNS, Math.max(...all.map((row) => row.length)));
    const [first = [], second] = all;
    // Its first line names the columns, unless there is a number in it as in the next one.
    const headed = first.slice(1).every((one) => Number.isNaN(numberOf(one))) && second !== undefined;
    const columns = Array.from({ length: width }, (_, at) => (headed ? (first[at] ?? "") : ""));
    const rows = headed ? all.slice(1) : all;
    return { columns, rows: rows.slice(0, MOST_ROWS).map((row) => columns.map((_, at) => typed(row[at]))) };
  }
  return {
    columns: ["", ""],
    rows: lines.slice(0, MOST_ROWS).map((line) => {
      const at = /:(?=[^:]*$)/.exec(line)?.index ?? -1;
      const value = lineOf(line.slice(at + 1));
      // `14:00` alone is a time and no number called 14.
      return at > 0 && (!/^\d{2}$/.test(value) || !/\d$/.test(line.slice(0, at)))
        ? [lineOf(line.slice(0, at)).replace(/^[-*•] /, ""), typed(value)]
        : [line, null];
    }),
  };
}

/** What stands inside a part: its table, its list, or its lines. */
export function fromInside(part: Element): Rows {
  const given = part.getAttribute("rows");
  if (given) return fromText(given);
  const table = part.querySelector("table");
  if (table) return fromTable(table);
  const items = [...part.querySelectorAll("li")];
  if (items.length > 0) return fromText(items.map((item) => lineOf(item.textContent ?? "")).join("\n"));
  return fromText(part.textContent ?? "");
}

/** The place of the column somebody means by `name`, or -1. */
export function placeOf({ columns }: Rows, name: string): number {
  const exact = columns.indexOf(name);
  if (exact >= 0) return exact;
  const plain = (text: string) =>
    text
      .trim()
      .toLowerCase()
      .replace(/[\s_-]+/g, " ");
  return columns.findIndex((column) => plain(column) === plain(name));
}

type Called = { name: string; title: string };
/** `Betrag, Datum: Tag` → the columns, and what each is called here. A column that has the whole of it as its name wins. */
export function listed(said: string | null, rows: Rows = EMPTY): Called[] {
  const whole = (said ?? "").trim();
  if (whole && placeOf(rows, whole) >= 0) return [{ name: whole, title: whole }];
  return whole
    .split(/[,|]/)
    .map((one) => one.trim())
    .filter(Boolean)
    .slice(0, MOST_COLUMNS)
    .map((one) => {
      if (placeOf(rows, one) >= 0) return { name: one, title: one };
      const at = one.search(/[:=]/);
      const name = at < 0 ? one : one.slice(0, at).trim();
      return { name, title: (at < 0 ? "" : one.slice(at + 1).trim()) || name };
    });
}

/** What stands behind the number in a cell somebody typed, such as € or kg. */
export const unitIn = (value: Cell): string =>
  typeof value === "string" && Number.isFinite(numberOf(value)) ? (value.split(/[\d\s.,]/).at(-1) ?? "") : "";

/** Whether a column is one of numbers: of one kind, for “250 g” and “2 heads” have no order and no sum. */
export const numeric = (cells: readonly Cell[]): boolean => {
  const said = cells.filter((value) => value !== null && value !== "");
  const units = new Set(said.map(unitIn).filter(Boolean));
  return (
    said.length > 0 &&
    units.size < 2 &&
    said.every((value) => momentOf(value) === null && Number.isFinite(numberOf(value)))
  );
};
