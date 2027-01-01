import type { components } from "@/api/schema";
import { t } from "@/i18n";
import type { Neighbour, Workspaces } from "@/workspaces/workspaces";

type Session = components["schemas"]["SessionSummary"];

export type CrewMember = {
  id: string;
  name: string;
  look: Neighbour["look"];
  connection: string | null;
  canRead: boolean;
  notice?: Neighbour;
};
type Mac = { id: string; name: string; local: boolean; online: boolean; heard?: string | null; members: CrewMember[] };

export function workspaceCrew(
  links: Workspaces | undefined,
  sessions: readonly Session[],
  neighbours: readonly Neighbour[],
): Mac[] {
  const local = sessions.filter((one) => one.state !== "retired");
  const home: Mac = {
    id: "local",
    name: links?.name || t("workflow.crew.thisMac"),
    local: true,
    online: true,
    members: local.map((one) => ({
      id: one.session_id,
      name: one.name,
      look: one.appearance ?? null,
      connection: null,
      canRead: true,
    })),
  };
  return [
    home,
    ...(links?.connections ?? [])
      .filter((link) => link.state === "joined")
      .map((link) => ({
        id: link.id,
        name: link.name,
        local: false,
        online: link.there,
        heard: link.heard,
        members: neighbours
          .filter((one) => one.connection === link.id)
          .map((one) => ({
            id: one.id,
            name: one.name,
            look: one.look,
            connection: link.id,
            notice: one,
            canRead: link.shares === "everything" && link.chats === "open" && link.there && one.there && one.chats,
          })),
      })),
  ];
}
