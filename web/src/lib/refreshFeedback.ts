import type { Query } from "@tanstack/react-query";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

/**
 * A heartbeat poll (every few seconds, on every screen) asks whether something changed; it refreshes nothing the
 * person sees. Counted, its short reads restarted the header's spin every two seconds, so the icon never came to rest.
 */
export const HEARTBEAT = { heartbeat: true } as const;

/** Whether a read counts for the header's refresh icon: everything but a heartbeat poll. */
export const shownRead = (query: Query) => query.meta?.heartbeat !== true;

/** A refresh in flight supersedes its previous failure; a successful read clears it. */
export function refreshIcon(busy: boolean, failed: boolean) {
  return cn(busy && "motion-safe:animate-spin", !busy && failed && "text-bad");
}

export function refreshName(label: string, busy: boolean, failed: boolean) {
  return !busy && failed ? `${label} — ${t("top.refreshFailed")}` : label;
}
