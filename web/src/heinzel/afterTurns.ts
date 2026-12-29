// What a Heinzel did in a turn shows at once wherever it stands, also beside its chat: the list of Heinzels says how far
// each one's record is, and when that moves, what is drawn from the record is read again.
import { type QueryFilters, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useHeinzelSessions } from "@/api/queries";
import type { components } from "@/api/schema";

const WORKING_MS = 2_000;
const RESTING_MS = 20_000;

type Summary = components["schemas"]["SessionSummary"];

/** A run writes many entries; what counts is that it began, and what stands after it. */
export const turnMark = ({ session_id: id, activity, last_seq: last }: Summary): string =>
  `${id} ${activity === "working" ? "works" : last}`;

/** The marks of all Heinzels in one, asked often while one of them works. */
export function useTurnMarks(): string | undefined {
  const { data } = useHeinzelSessions(true, (list) =>
    list?.sessions?.some(({ activity }) => activity === "working") ? WORKING_MS : RESTING_MS,
  );
  return data?.sessions?.map(turnMark).sort().join("\n");
}

/** Reads these again each time the mark moves; not for the first one, for what has just opened is read anyway. */
export function useReadAfterTurns(mark: string | undefined, queries: readonly QueryFilters[]) {
  const client = useQueryClient();
  const seen = useRef(mark);
  const now = useRef(queries);
  now.current = queries;
  useEffect(() => {
    if (mark === undefined || mark === seen.current) return;
    if (seen.current !== undefined) for (const query of now.current) void client.invalidateQueries(query);
    seen.current = mark;
  }, [client, mark]);
}
