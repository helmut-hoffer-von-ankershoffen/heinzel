// The list of Heinzels says how far each one's record is: when that moves, a report may stand on Today.
import { useHeinzelSessions } from "@/api/queries";
import type { components } from "@/api/schema";

const WORKING_MS = 2_000;
const RESTING_MS = 20_000;

type Summary = components["schemas"]["SessionSummary"];

/** A run writes many entries; what counts is that it began, and what stands after it. */
const turnMark = ({ session_id: id, activity, last_seq: last }: Summary): string =>
  `${id} ${activity === "working" ? "works" : last}`;

/** The marks of all Heinzels in one, asked often while one of them works. */
export function useTurnMarks(): string | undefined {
  const { data } = useHeinzelSessions(true, (list) =>
    list?.sessions?.some(({ activity }) => activity === "working") ? WORKING_MS : RESTING_MS,
  );
  return data?.sessions?.map(turnMark).sort().join("\n");
}
