// One rule for every panel that shows what it read last: is this fresh, since when is it not, and may one act on it.
// A failed read never empties a panel: what was read stays readable, marked with its time. A button that acts on it, such
// as Join for a meeting, goes while it is not fresh: the meeting may have moved. A refused sign-in is no failed read: it
// ends what was shown, until a read succeeds again (`forgetRefused`, wired into the app's one query cache).
import type { Query } from "@tanstack/react-query";
import { ApiError } from "./client";

/** A read outside the typed client that the server answered with an error; `answered` is its HTTP status. */
export class ReadError extends Error {
  constructor(
    readonly answered: number,
    message: string,
  ) {
    super(message);
  }
}

/** Whether the server refused this browser: its sign-in is gone, or it may no longer read this. */
export function refusedRead(error: unknown): boolean {
  const status = error instanceof ApiError ? error.status : error instanceof ReadError ? error.answered : null;
  return status === 401 || status === 403;
}

/** Drops what a refused query kept, so a later failure of another kind can never bring it back. */
export function forgetRefused(error: unknown, query: Query<unknown, unknown, unknown>): void {
  if (refusedRead(error) && query.state.data !== undefined) query.setState({ data: undefined, dataUpdatedAt: 0 });
}

/** What the helper needs of a query's result; `data` stays undefined until something was read. */
export type Read = { data?: unknown; error?: unknown; dataUpdatedAt?: number };
export type Standing = {
  /** There is something to show: everything was read once, and no read was refused since. */
  shown: boolean;
  /** It is as fresh as it gets: a button may act on it. */
  act: boolean;
  /** Since when it is not fresh, in milliseconds; null while it is, and while nothing is shown. */
  since: number | null;
};

/** How several reads that make one panel stand together: the oldest that is not fresh decides. */
export function standing(...reads: readonly Read[]): Standing {
  const shown = reads.every((read) => read.data !== undefined && !refusedRead(read.error));
  const old = shown ? reads.filter((read) => read.error) : [];
  return {
    shown,
    act: shown && old.length === 0,
    since: old.length ? Math.min(...old.map((read) => read.dataUpdatedAt ?? 0)) : null,
  };
}
