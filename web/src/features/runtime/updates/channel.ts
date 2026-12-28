// The update channel (setting `hz.update_channel`) as Settings → Updates and the Updates pane show it: which values the
// app may save, their plain names, and what Beta and Dev take today, from the same release lookup the updater
// uses (`hz system channel`, which changes nothing without `to` and `yes`).
import { useQuery } from "@tanstack/react-query";
import { api, type SchemaChannelReport, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { t } from "@/i18n";

export const CHANNEL_KEY = "hz.update_channel";
const CHANNELS = ["stable", "beta", "dev", "main"] as const;
export type Channel = (typeof CHANNELS)[number];

export const isChannel = (value: unknown): value is Channel =>
  typeof value === "string" && (CHANNELS as readonly string[]).includes(value);

/**
 * The channels offered as a choice: Stable, Beta and Dev, and Main only to someone already on it (it is chosen with
 * `hz system channel --to main`). Only values the setting's own schema allows are ever offered.
 */
export function offeredChannels(current: unknown, allowed?: readonly unknown[]): Channel[] {
  const known = (value: Channel) => !allowed || allowed.includes(value);
  return CHANNELS.filter((value) => known(value) && (value !== "main" || current === "main"));
}

export function channelName(value: unknown): string {
  if (value === "dev") return t("channel.dev");
  if (value === "beta") return t("channel.beta");
  if (value === "main") return t("channel.main");
  return t("channel.stable");
}

/** The channel report: the statement for the chosen channel and the releases Beta and Dev take today. Read once a while. */
export function useChannelReport(value: unknown, enabled = true) {
  return useQuery({
    enabled,
    queryKey: keys.system.channel(value),
    queryFn: () => unwrap(api.POST("/system/channel")),
    // An answer that could not name Beta's or Dev's release is asked again at the next look, not kept a while.
    staleTime: ({ state }) => (state.data && (!state.data.beta || !state.data.dev) ? 0 : 5 * 60_000),
  });
}

/**
 * Why nothing is on Beta and what it gets until then, from what the channels take now. Beta never takes a test version
 * `X.Y.ZrcN`, only candidates with a plain number, once they passed (`services/install/_channels.py`).
 */
function emptyBeta(stable: string, dev: string | null | undefined): string {
  const [, next, test] = /^(\d+\.\d+\.\d+)(rc\d+)?$/.exec(dev ?? "") ?? [];
  if (next && test) return t("channel.noBeta.test", { next, stable });
  if (next && next !== stable) return t("channel.noBeta.tried", { next, stable });
  return t("channel.noBeta", { stable });
}

/** "Beta today: …" and "Dev today: …" in plain words; none until the report answered. */
export function channelsToday(
  report: (Pick<SchemaChannelReport, "beta" | "dev"> & { beta_is_stable?: boolean }) | undefined,
): string[] {
  if (!report) return [];
  return (["beta", "dev"] as const).map((channel) => {
    const version = report[channel];
    if (channel === "beta" && version && report.beta_is_stable) return emptyBeta(version, report.dev);
    return version
      ? t("channel.today", { channel: channelName(channel), version })
      : t("channel.todayUnknown", { channel: channelName(channel) });
  });
}

/** With a version newer than the channel's newest installed: it stays, nothing is downgraded; null otherwise. */
export function staysLine(
  channel: unknown,
  report: Pick<SchemaChannelReport, "installed" | "installed_ahead"> | undefined,
): string | null {
  if (channel === "main" || !report?.installed_ahead || !report.installed) return null;
  return t("channel.stays", { version: report.installed, channel: channelName(channel) });
}

/**
 * The server's sentences about what Beta or Dev has but does not offer, such as a version that did not pass its tests,
 * one per line: the newest such version, and the installed one when it did not pass either (ADR 0209).
 */
export const leftOutLines = (said: string | null | undefined): string[] => said?.split("\n").filter(Boolean) ?? [];

/** A save's failure as one plain sentence that says nothing changed. */
export function saveFailed(error: unknown): string {
  const reason = (error instanceof Error ? error.message : String(error)).trim() || "no reason was given.";
  return t("channel.failed", { reason: /[.!?]$/.test(reason) ? reason : `${reason}.` });
}
