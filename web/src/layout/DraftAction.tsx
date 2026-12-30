// The way to the box for a new Heinzel, from a pane. It is a link, so a new tab works; the press itself keeps the chat of
// the newest address, also while that is not drawn yet.
import { Plus } from "lucide-react";
import type { MouseEvent } from "react";
import { useNavigate } from "react-router";
import { PaneAction } from "@/components/PaneActions";
import { useNewestParams } from "@/lib/address";
import { createDraftPath } from "@/lib/chatIntent";

export function DraftAction({ drawn, children }: Readonly<{ drawn: URLSearchParams; children: string }>) {
  const navigate = useNavigate();
  const newest = useNewestParams();
  return (
    <PaneAction
      icon={Plus}
      to={createDraftPath(drawn)}
      onClick={(event?: MouseEvent) => {
        if (!event || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        void navigate(createDraftPath(newest()));
      }}
    >
      {children}
    </PaneAction>
  );
}
DraftAction.paneAction = true;
