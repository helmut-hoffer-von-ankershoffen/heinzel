// Where a reader is: in which list, at which of its things, and through which lists they came, so that Back leads to the
// very place one came from.
import { useState } from "react";

type Stop = { refs: readonly string[]; at: number };

export type ReadingPath = {
  /** What is read now; null while nothing is. */
  at: string | null;
  /** The thing the last Back came from: its row gets the focus again. */
  left: string | null;
  deep: boolean;
  previous: (() => void) | null;
  next: (() => void) | null;
  /** Reads one of these; from a text that lists others, one step further in. */
  open: (ref: string, refs: readonly string[]) => void;
  back: () => void;
};

export function useReadingPath(): ReadingPath {
  const [{ stops, left }, setPath] = useState<{ stops: readonly Stop[]; left: string | null }>({
    stops: [],
    left: null,
  });
  const last = stops.at(-1);
  const step = (by: number) => {
    if (!last) return null;
    const to = last.at + by;
    if (to < 0 || to >= last.refs.length) return null;
    return () => setPath({ stops: [...stops.slice(0, -1), { ...last, at: to }], left: null });
  };
  return {
    at: last?.refs[last.at] ?? null,
    left,
    deep: stops.length > 1,
    previous: step(-1),
    next: step(1),
    open: (ref, refs) => setPath({ stops: [...stops, { refs, at: Math.max(0, refs.indexOf(ref)) }], left: null }),
    back: () => setPath({ stops: stops.slice(0, -1), left: last?.refs[last.at] ?? null }),
  };
}
