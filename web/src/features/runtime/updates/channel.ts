// The update channel (setting `hz.update_channel`) as Settings → Updates and the Updates pane show it: which values the
// app may save, their plain names, and what the edge channel takes today, from the same release lookup the updater
// uses (`hz system channel`, which changes nothing without `to` and `yes`).
import { useQuery } from "@tanstack/react-query";
import { api, type SchemaChannelReport, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { t } from "@/i18n";

export const CHANNEL_KEY = "hz.update_channel";
const CHANNELS = ["stable", "edge", "main"] as const;
export type Channel = (typeof CHANNELS)[number];

export const isChannel = (value: unknown): value is Channel =>
  typeof value === "string" && (CHANNELS as readonly string[]).includes(value);

/**
 * The channels offered as a choice: Stable and Edge, and Main only to someone already on it (it is chosen with
 * `hz system channel --to main`). Only values the setting's own schema allows are ever offered.
 */
export function offeredChannels(current: unknown, allowed?: readonly unknown[]): Channel[] {
  const known = (value: Channel) => !allowed || allowed.includes(value);
  return CHANNELS.filter((value) => known(value) && (value !== "main" || current === "main"));
}

export function channelName(value: unknown): string {
  if (value === "edge") return t("channel.edge");
  if (value === "main") return t("channel.main");
  return t("channel.stable");
}

/** The channel report: the statement for the chosen channel and the release edge takes today. Read once a while. */
export function useChannelReport(value: unknown, enabled = true) {
  return useQuery({
    enabled,
    queryKey: keys.system.channel(value),
    queryFn: () => unwrap(api.POST("/system/channel")),
    staleTime: 5 * 60_000,
  });
}

/** "Edge today: …" in plain words; null until the report answered. */
export function edgeToday(report: Pick<SchemaChannelReport, "edge" | "edge_candidate"> | undefined): string | null {
  if (!report) return null;
  if (!report.edge) return t("channel.edgeUnknown");
  return report.edge_candidate
    ? t("channel.edgeRc", { version: report.edge })
    : t("channel.edgeNone", { version: report.edge });
}

/** On Stable with a release candidate installed: it stays, nothing is downgraded; null otherwise. */
export function staysLine(
  channel: unknown,
  report: Pick<SchemaChannelReport, "installed" | "installed_candidate"> | undefined,
): string | null {
  if (channel !== "stable" || !report?.installed_candidate || !report.installed) return null;
  return t("channel.stays", { version: report.installed });
}

/** A save's failure as one plain sentence that says nothing changed. */
export function saveFailed(error: unknown): string {
  const reason = (error instanceof Error ? error.message : String(error)).trim() || "no reason was given.";
  return t("channel.failed", { reason: /[.!?]$/.test(reason) ? reason : `${reason}.` });
}
