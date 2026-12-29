// A Heinzel that lives in another workspace of yours, in the list with your own ones. A press opens its chat where it
// lives: the app goes to that workspace in the same window, and a browser follows the link. Once its person has let that
// workspace's chats open here, the chat opens here instead (ADR 0243).
import { ChevronRight } from "lucide-react";
import type { MouseEvent } from "react";
import { format, t } from "@/i18n";
import { nativeWorkspaces } from "@/layout/titlebar";
import { useOpenChat } from "@/lib/chatIntent";
import { cn } from "@/lib/utils";
import { type Neighbour, useNeighbours } from "@/workspaces/workspaces";
import { ActivityFace } from "./ActivityFace";

function line(one: Neighbour): string {
  const name = one.workspace;
  if (!one.there)
    return one.heard
      ? t("workspaces.offSince", { name, when: format.dateTime(one.heard) })
      : t("workspaces.off", { name });
  const [first] = one.jobs;
  const next = first ? `${first.title}, ${first.runs}` : one.wakes?.[0];
  return [t("workspaces.livesOn", { name }), ...(next ? [next] : [])].join(" · ");
}

/** An app that can't go there by itself, or isn't signed in there, shows its list of workspaces. */
async function openThere(one: Neighbour, app: NonNullable<ReturnType<typeof nativeWorkspaces>>) {
  const gone = await app.chat?.(one.home, one.id).catch(() => false);
  if (gone !== true) await app.open().catch(() => undefined);
}

/**
 * `says`: what stands below its name; without it where it lives and its first job. `small`: in the narrow list of the
 * chat's header, as its other rows are.
 */
export function NeighbourRow({
  one,
  face,
  says,
  small,
}: Readonly<{ one: Neighbour; face: string; says?: string; small?: boolean }>) {
  const openChat = useOpenChat();
  const go = (event: MouseEvent) => {
    if (one.chats) {
      if (event.metaKey || event.ctrlKey || event.shiftKey) return; // a window of its own, which the browser opens
      event.preventDefault();
      openChat(one.id);
      return;
    }
    const app = nativeWorkspaces();
    if (!app) return;
    event.preventDefault();
    void openThere(one, app);
  };
  return (
    <li>
      <a
        href={one.chats ? `?chat=${one.id}` : `${one.home}${one.path}`}
        data-nav-row
        onClick={go}
        className={cn(
          "flex min-w-0 items-center rounded-lg",
          small
            ? "min-h-11 gap-2.5 px-2.5 py-1.5 text-ui hover:bg-accent"
            : "min-h-14 gap-3 px-3 py-2 hover:bg-accent/60",
        )}
      >
        <ActivityFace appearance={one.look} className={face} />
        <span className="min-w-0 flex-1">
          <span className={cn("block", small ? "truncate" : "font-medium [overflow-wrap:anywhere]")}>{one.name}</span>{" "}
          <span
            className={cn(
              "block text-muted-foreground",
              small ? "truncate text-ui-sm" : "text-sm [overflow-wrap:anywhere]",
            )}
          >
            {says ?? line(one)}
          </span>
        </span>
        <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      </a>
    </li>
  );
}

/** The same in the chat's own list, below the Heinzels that live here; nothing while there are none. */
export function NeighbourRows() {
  const elsewhere = useNeighbours().data ?? [];
  return elsewhere.map((one) => (
    <NeighbourRow key={`${one.connection}:${one.id}`} one={one} face="size-7 shrink-0 overflow-hidden" small />
  ));
}
