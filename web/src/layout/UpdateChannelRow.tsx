// The update channel in Settings → Updates (bead 51mra): Stable (the default), Beta or Dev as one choice, what
// Beta and Dev take today, and a question before either. A choice is saved at once with `hz system config set hz.update_channel`, whose
// validation is the server's; the row itself only ever sends a channel it offered. The setting is live: the next
// update check reads it, nothing installs now.
import { Check, FlaskConical, GitBranch, Hammer, ShieldCheck, X } from "lucide-react";
import { useId, useRef, useState } from "react";
import type { SchemaSettingInfo } from "@/api/client";
import { useSetSetting } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { type Segment, SegmentedControl } from "@/components/ui/segmented";
import {
  CHANNEL_KEY,
  type Channel,
  channelName,
  channelsToday,
  isChannel,
  leftOutLines,
  offeredChannels,
  saveFailed,
  staysLine,
  useChannelReport,
} from "@/features/runtime/updates/channel";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { type Location, SettingLocation } from "./SettingsNavigation";
import { type JsonSchema, unwrap } from "./settingSchema";

/** What updates by itself on the channels that take releases before Stable. */
const updatesOf = (channel: Channel | null): string | null =>
  channel === "dev" ? t("channel.devUpdates") : channel === "beta" ? t("channel.betaUpdates") : null;

const ICONS = { stable: ShieldCheck, beta: FlaskConical, dev: Hammer, main: GitBranch } as const;

export function UpdateChannelRow({ setting, location }: { setting: SchemaSettingInfo; location?: Location }) {
  const save = useSetSetting();
  const titleId = useId();
  const raw = setting.value ?? setting.default;
  const current: Channel = isChannel(raw) ? raw : "stable";
  const fromEnv = setting.source === "env";
  const allowed = unwrap((setting.json_schema ?? undefined) as JsonSchema | undefined)?.enum;
  const offered = offeredChannels(current, allowed);
  const report = useChannelReport(current);
  const [asking, setAsking] = useState<Channel | null>(null);
  const [saved, setSaved] = useState<Channel | null>(null);
  const question = useRef<HTMLDivElement>(null);
  usePaneFocus({ open: asking !== null, pane: question, onClose: () => setAsking(null) });
  const choose = (next: Channel) => {
    // Never send a value the row did not offer, whatever reached the handler.
    if (!offered.includes(next) || next === current || save.isPending || fromEnv) return;
    if (next === "dev" || next === "beta") {
      setAsking(next);
      return;
    }
    commit(next);
  };
  const commit = (next: Channel) => {
    setAsking(null);
    setSaved(null);
    save.mutate({ key: CHANNEL_KEY, value: next }, { onSuccess: () => setSaved(next) });
  };
  const segments: Segment<Channel>[] = offered.map((value) => ({
    value,
    label: channelName(value),
    icon: ICONS[value],
  }));
  const updates = updatesOf(current);
  const stays = staysLine(current, report.data);
  return (
    <li
      className="rounded-sm border-b border-border/70 py-4 last:border-b-0 focus:bg-accent/40"
      data-setting={CHANNEL_KEY}
      tabIndex={-1}
    >
      <div className="flex flex-wrap items-start gap-x-6 gap-y-2 max-sm:flex-col">
        <div className="min-w-0 flex-[1_1_16rem] max-sm:flex-auto">
          <p id={titleId} className="text-ui">
            {t("channel.title")}
          </p>
          {location && <SettingLocation title={t("channel.title")} location={location} />}
          <p className="mt-0.5 text-sm text-muted-foreground">{t("channel.stableWhat")}</p>
          <p className="mt-0.5 text-sm text-muted-foreground">{t("channel.betaWhat")}</p>
          <p className="mt-0.5 text-sm text-muted-foreground">{t("channel.devWhat")}</p>
          {channelsToday(report.data).map((line) => (
            <p key={line} className="mt-1 text-sm">
              {line}
            </p>
          ))}
          {leftOutLines(report.data?.left_out).map((line) => (
            <p key={line} className="mt-1 text-sm">
              {line}
            </p>
          ))}
          {stays && <p className="mt-1 text-sm">{stays}</p>}
          {updates && <p className="mt-1 text-sm">{updates}</p>}
          {fromEnv && <p className="mt-1 text-xs text-warn">{t("channel.fromEnv", { env: setting.env ?? "" })}</p>}
          {saved && !save.isPending && (
            <p role="status" className="mt-1 text-sm">
              {t("channel.saved", { channel: channelName(saved) })}
            </p>
          )}
          {save.error && (
            <p role="alert" className="mt-1 text-sm text-bad">
              {saveFailed(save.error)}
            </p>
          )}
        </div>
        <fieldset disabled={fromEnv} className="w-64 shrink-0 max-sm:w-full">
          <SegmentedControl
            legend={t("channel.title")}
            labelledBy={titleId}
            segments={segments}
            value={current}
            busy={save.isPending ? (save.variables?.value as Channel) : null}
            onSelect={choose}
          />
        </fieldset>
      </div>
      {asking && (
        <div
          ref={question}
          role="alertdialog"
          aria-label={t("channel.confirmTitle", { channel: channelName(asking) })}
          className="mt-3 space-y-2 rounded-xl border border-border p-3"
        >
          <p className="text-ui">{t("channel.confirmTitle", { channel: channelName(asking) })}</p>
          {/* What the channel is and takes today stands just above; the question says what changes for updating. */}
          <p>{t("channel.confirmWhat")}</p>
          <p>{updatesOf(asking)}</p>
          <PaneActions align="end" words="all">
            <PaneAction key="cancel" icon={X} autoFocus onClick={() => setAsking(null)}>
              {t("channel.cancel")}
            </PaneAction>
            <PaneAction key="confirm" icon={Check} primary disabled={save.isPending} onClick={() => commit(asking)}>
              {t("channel.confirm", { channel: channelName(asking) })}
            </PaneAction>
          </PaneActions>
        </div>
      )}
    </li>
  );
}
