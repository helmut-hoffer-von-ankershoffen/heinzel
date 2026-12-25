// On Today a report stands as soon as its run is done, not at the card's next minute: the list of Heinzels says when one
// begins and ends its work, and then the card is read again.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { keys } from "@/api/keys";
import { useHeinzelSessions } from "@/api/queries";

const WORKING_MS = 2_000;
const RESTING_MS = 20_000;

export function useReportsFollowRuns() {
  const client = useQueryClient();
  const { data } = useHeinzelSessions(true, (list) =>
    list?.sessions?.some(({ activity }) => activity === "working") ? WORKING_MS : RESTING_MS,
  );
  // A run writes many entries; what counts is that it began, and what stands after it.
  const now = data?.sessions
    ?.map((one) => `${one.session_id} ${one.activity === "working" ? "works" : one.last_seq}`)
    .sort()
    .join("\n");
  useEffect(() => {
    // Also when Today opens: the card kept from the last visit may be older than the report.
    if (now) void client.invalidateQueries({ queryKey: keys.ui.widget("heinzel:job-reports"), exact: true });
  }, [client, now]);
}
