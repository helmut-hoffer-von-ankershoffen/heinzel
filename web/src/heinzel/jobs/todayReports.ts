// On Today a report stands as soon as its run is done, not at the card's next minute: the list of Heinzels says when one
// begins and ends its work, and then the card is read again.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { keys } from "@/api/keys";
import { useTurnMarks } from "@/heinzel/afterTurns";

export function useReportsFollowRuns() {
  const client = useQueryClient();
  const now = useTurnMarks();
  useEffect(() => {
    // Also when Today opens: the card kept from the last visit may be older than the report.
    if (now) void client.invalidateQueries({ queryKey: keys.ui.widget("heinzel:job-reports"), exact: true });
    // What it made or changed in that turn stands there at once, too.
    if (now) void client.invalidateQueries({ queryKey: keys.heinzel.artifacts });
  }, [client, now]);
}
