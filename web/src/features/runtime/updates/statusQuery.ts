import type { Query } from "@tanstack/react-query";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import { readUpdateStatus, type UpdateStatus } from "./controller";
import { appWord } from "./desktopCountdown";
import { updateLine } from "./updateLine";

/** A restart that is due: of the app that may follow now, or of a server that runs an older hz than is installed. */
const underWay = (status: UpdateStatus | undefined) =>
  status === undefined || Boolean(status.installed) || Boolean(status.desktop?.behind && !status.desktop.held);

/** How the footer polls the update facts: closely, also unseen, where a Mac app follows this server and it is time. */
export const updateStatusPoll = (watchDesktop: boolean) => ({
  queryFn: ({ signal }: { signal: AbortSignal }) => readUpdateStatus(signal, appWord()),
  refetchInterval: (query: Pick<Query<UpdateStatus>, "state">) =>
    watchDesktop ? updateLine.pace(underWay(query.state.data)) : 60_000,
  refetchIntervalInBackground: watchDesktop,
  retry: false,
  meta: HEARTBEAT,
});
