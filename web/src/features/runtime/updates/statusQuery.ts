import { HEARTBEAT } from "@/lib/refreshFeedback";
import { readUpdateStatus } from "./controller";
import { appWord } from "./desktopCountdown";

/** How the footer polls the update facts: every two seconds, also unseen, where a Mac app follows this server. */
export const updateStatusPoll = (watchDesktop: boolean) => ({
  queryFn: ({ signal }: { signal: AbortSignal }) => readUpdateStatus(signal, appWord()),
  refetchInterval: watchDesktop ? 2_000 : 60_000,
  refetchIntervalInBackground: watchDesktop,
  retry: false,
  meta: HEARTBEAT,
});
