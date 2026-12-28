// Stands in the place of what is being read, or could not be, in the words of the talk around.
import { Button } from "@/components/ui/button";
import { useSay } from "./talk";

type Read = { isError: boolean; isFetching: boolean; refetch: () => unknown };

export function Reading({ read }: Readonly<{ read: Read }>) {
  const say = useSay();
  if (read.isError)
    return (
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <p role="alert" className="min-w-0 flex-1">
          {say("steps.unread")}
        </p>
        <Button type="button" data-pane-action size="sm" disabled={read.isFetching} onClick={() => void read.refetch()}>
          {say("steps.again")}
        </Button>
      </div>
    );
  return (
    <div role="status" aria-label={say("steps.reading")} className="flex flex-col gap-2 py-1">
      <span className="h-3 w-3/4 rounded bg-muted motion-safe:animate-pulse" />
      <span className="h-3 w-1/2 rounded bg-muted motion-safe:animate-pulse" />
    </div>
  );
}
