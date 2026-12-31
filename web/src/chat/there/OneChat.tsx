// The chat of one Heinzel, wherever it lives. One that this hz doesn't know may live on another computer of the person:
// then its chat opens all the same (ADR 0243), and when it no longer may, it says so in its place.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { keys } from "@/api/keys";
import { useThere } from "@/api/there";
import { DurableSession } from "@/chat/DurableSession";
import { BareHead } from "@/chat/inside/WayBack";
import { Button } from "@/components/ui/button";
import { NeighbourRow } from "@/heinzel/NeighbourRow";
import { t } from "@/i18n";
import { useSearchParams } from "@/lib/address";
import { clearChatLink } from "@/lib/chatIntent";
import { useNeighbours } from "@/workspaces/workspaces";
import { isClosed, readChat } from "./readThere";

export function OneChat({ sessionId, onClose }: Readonly<{ sessionId: string; onClose: () => void }>) {
  const client = useQueryClient();
  const there = useThere(sessionId);
  // Only looked at: the chat below reads it.
  const read = useQuery({
    queryKey: keys.heinzel.session(sessionId),
    queryFn: () => readChat(client, sessionId),
    enabled: false,
    retry: false,
  });
  const neighbours = useNeighbours(there !== undefined || (read.isError && !read.data));
  const one = neighbours.data?.find(({ id }) => id === sessionId);
  const closed = there !== undefined && (isClosed(read.error) || one?.chats === false);
  // Open again: hz was asked after the last no.
  const again = closed && one?.chats === true && neighbours.dataUpdatedAt > read.errorUpdatedAt;
  useEffect(() => {
    if (again) void client.resetQueries({ queryKey: keys.heinzel.session(sessionId) });
  }, [again, client, sessionId]);
  if (closed && !again)
    return (
      <Closed place={there.workspace} name={one?.name ?? ""} row={one && <NeighbourRow one={one} face="size-10" />} />
    );
  return <DurableSession key={there?.connection ?? "here"} sessionId={sessionId} onClose={onClose} />;
}

/** Nothing of the conversation stays on the screen once chats are switched off on either side. */
function Closed({ place, name, row }: Readonly<{ place: string; name: string; row: React.ReactNode }>) {
  const [, setParams] = useSearchParams();
  return (
    <>
      <BareHead />
      <div className="space-y-3 p-3 text-sm">
        <p role="status">{t("there.closed", { place, name })}</p>
        <p className="text-muted-foreground">{t("there.closedHow", { place })}</p>
        {row && <ul className="rounded-xl border border-border bg-card">{row}</ul>}
        <Button
          type="button"
          variant="outline"
          onClick={() =>
            setParams((current) => {
              const next = new URLSearchParams(current);
              clearChatLink(next);
              return next;
            })
          }
        >
          {t("there.toMine")}
        </Button>
      </div>
    </>
  );
}
