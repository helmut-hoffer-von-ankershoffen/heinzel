// What hz recorded of approved reads that were made again: whether the same came back. Below an answer stands what
// belongs to it; what belongs to no answer in sight stands "For programmers" in the tab "Done".
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { api } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { result } from "./sessionQuery";

type Snapshot = components["schemas"]["InputSnapshotView"];

export function inputComparison(status: Snapshot["status"]): string {
  if (status === "first") return "first recorded result";
  return status === "unchanged"
    ? "same exact result as the previous read under this approval"
    : "different exact result from the previous read under this approval";
}

export const useReadComparisons = (sessionId: string) =>
  useQuery({
    queryKey: keys.heinzel.inputSnapshotHistory(sessionId),
    queryFn: async () => {
      const page = await result(
        api.GET("/heinzel/input-snapshot-history", { params: { query: { session_id: sessionId, limit: 20 } } }),
      );
      if (
        page.session_id !== sessionId ||
        page.items.length > 20 ||
        page.items.some(
          (item, index) =>
            !Number.isInteger(item.seq) ||
            item.seq <= (index === 0 ? 0 : (page.items[index - 1]?.seq ?? 0)) ||
            !/^interactive-[0-9a-f]{64}$/.test(item.turn_id) ||
            !["first", "unchanged", "changed"].includes(item.status),
        )
      )
        throw new Error("Unexpected input history");
      return page;
    },
    retry: false,
  });

/** `answered`: the turns whose answer is in the chat, where the comparison stands below it. */
export function ReadComparisons({
  sessionId,
  answered,
}: Readonly<{ sessionId: string; answered: ReadonlySet<string> }>): ReactNode {
  const read = useReadComparisons(sessionId);
  if (read.isError) return <p role="alert">Input comparison history is unavailable.</p>;
  if (!read.data?.items.length) return null;
  return (
    <section aria-label="Recent input comparisons" className="space-y-1 text-xs text-muted-foreground">
      <p>
        Showing up to 20 recent approved read comparisons. Exact results may omit source events; this is not event
        deduplication or complete history.
      </p>
      {read.data.items
        .filter((item) => !answered.has(item.turn_id))
        .map((item) => (
          <p key={item.seq}>Read without a visible reply: {inputComparison(item.status)}.</p>
        ))}
    </section>
  );
}
