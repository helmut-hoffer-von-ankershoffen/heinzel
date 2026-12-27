// Where the messages between Heinzels stand in a chat. The chat's own record doesn't have them; what puts them in their
// place is the moment they came: what this Heinzel wrote when it wrote it, what it got in the turn that read it.
import type { CrewMessage } from "./types";

/** As much of a row of the conversation as is needed to find the place beside it. */
export type Row = {
  role: string;
  text: string;
  at?: string | null;
  job_run?: { job_id: string; outcome: string } | null;
};
export type Placed = {
  /** What stands above the row of this index. */
  before: Map<number, CrewMessage[]>;
  /** What stands below the last row. */
  end: CrewMessage[];
  /** What has arrived and is read next. */
  waiting: CrewMessage[];
  /** hz's lines "Message from Nele, 10:32": the message itself stands there, so they have nothing to add. */
  covered: Set<number>;
};

/** A turn that others' messages began is a run of this name (ADR 0217). */
const WOKEN = "messages";
export const isWoken = (row: Row): boolean => row.job_run?.job_id === WOKEN;

export const isBy = (message: CrewMessage, session: string): boolean =>
  message.by?.heinzel === session && !message.by.workspace;

const timeOf = (row: Row): number => (row.at ? Date.parse(row.at) : Number.NaN);

/** How far a message has come with this Heinzel, if it is one of its readers. */
const mineOf = (message: CrewMessage, session: string) =>
  message.reached?.find(({ to }) => to.heinzel === session && !to.workspace);

/** The first row that came at this moment or later. */
function rowFrom(rows: Row[], at: number): number {
  const index = rows.findIndex((row) => timeOf(row) >= at);
  return index < 0 ? rows.length : index;
}

/**
 * The row above which a message stands, or null while it isn't read. hz says since when a message is read, and once the
 * turn that read it is over, when that turn ended: then it stands above the report that came just before.
 */
function rowOf(message: CrewMessage, rows: Row[], session: string): number | null {
  if (isBy(message, session)) return rowFrom(rows, Date.parse(message.at));
  const mine = mineOf(message, session);
  if (mine?.state !== "read") return null;
  const at = Date.parse(mine.at);
  if (!mine.over) return rowFrom(rows, at);
  const last = rows.findLastIndex((row) => timeOf(row) <= at);
  const row = rows[last];
  // A turn of the person's that was stopped has no report: then it stands below what they wrote.
  return row?.role === "user" && !isWoken(row) ? last + 1 : Math.max(last, 0);
}

/**
 * `older`, `newer`: the conversation goes on above the first row, or below the last one; what belongs there is left out.
 * `stays`: a line of hz's own that says more than the message, such as why nothing came of it.
 */
export function placed(
  messages: CrewMessage[],
  rows: Row[],
  session: string,
  { older, newer, stays }: { older: boolean; newer: boolean; stays: (index: number) => boolean },
): Placed {
  const found: Placed = { before: new Map(), end: [], waiting: [], covered: new Set() };
  // News of its own, that something it began has ended, bears its own name and wakes it all the same.
  const got = (message: CrewMessage) => message.kind !== "message" || !isBy(message, session);
  // An answer stands below what it answers, also where another Mac's clock is ahead.
  const written = new Map(messages.map((one) => [one.message_id, Date.parse(one.at)]));
  for (const { answers, message_id } of messages) {
    const [asked, said] = [answers && written.get(answers), written.get(message_id)];
    if (answers && asked && said && asked >= said) written.set(answers, said - 1);
  }
  const inOrder = [...messages].sort((a, b) => (written.get(a.message_id) ?? 0) - (written.get(b.message_id) ?? 0));
  const put = (index: number, some: CrewMessage[]) => {
    if (index < rows.length) found.before.set(index, [...(found.before.get(index) ?? []), ...some]);
    else if (!newer) found.end.push(...some);
  };
  for (const message of inOrder) {
    const index = rowOf(message, rows, session);
    if (index === null) {
      if (!newer) found.waiting.push(message);
    } else if (index !== 0 || !older) put(index, [message]);
  }
  // Backwards: what is handed on goes above what already stands there.
  for (let index = rows.length - 1; index >= 0; index -= 1) {
    const row = rows[index];
    if (row?.role !== "user" || !isWoken(row) || stays(index)) continue;
    const came = found.before.get(index) ?? [];
    const last = index + 1 >= rows.length;
    const below = last ? found.end : (found.before.get(index + 1) ?? []);
    if (![...came, ...below].some(got)) continue;
    found.covered.add(index);
    if (came.length === 0) continue;
    found.before.delete(index);
    if (last) found.end.unshift(...came);
    else found.before.set(index + 1, [...came, ...below]);
  }
  return found;
}

/**
 * The report of a turn that messages began, without the messages. hz writes them in front of it as quotes, for a
 * terminal and a phone; here each stands above it as a line of its own. `count`: how many do.
 */
export function withoutQuotes(text: string, count: number): string {
  const lines = text.split("\n");
  let next = 0;
  for (let left = count; left > 0; left -= 1) {
    let at = next;
    while (lines[at]?.trim() === "") at += 1;
    if (!lines[at]?.startsWith(">")) break;
    while (lines[at]?.startsWith(">")) at += 1;
    next = at;
  }
  return lines.slice(next).join("\n").trim() || text;
}
