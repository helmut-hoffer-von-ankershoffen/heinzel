// The update channel in Settings → Updates (bead 51mra): Stable (the default) or Edge as one choice, what Edge takes
// today, and a question before Edge. A choice is saved at once with `hz system config set hz.update_channel`, whose
// validation is the server's; the row itself only ever sends a channel it offered. The setting is live: the next
// update check reads it, nothing installs now.
import { Check, FlaskConical, GitBranch, ShieldCheck, X } from "lucide-react";
import { useId, useState } from "react";
import type { SchemaSettingInfo } from "@/api/client";
import { useSetSetting } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { type Segment, SegmentedControl } from "@/components/ui/segmented";
import {
  CHANNEL_KEY,
  type Channel,
  channelName,
  edgeToday,
  isChannel,
  offeredChannels,
  saveFailed,
  staysLine,
  useChannelReport,
} from "@/features/runtime/updates/channel";
import { t } from "@/i18n";
import { type JsonSchema, unwrap } from "./settingSchema";

const ICONS = { stable: ShieldCheck, edge: FlaskConical, main: GitBranch } as const;

export function UpdateChannelRow({ setting }: { setting: SchemaSettingInfo }) {
  const save = useSetSetting();
  const titleId = useId();
  const raw = setting.value ?? setting.default;
  const current: Channel = isChannel(raw) ? raw : "stable";
  const fromEnv = setting.source === "env";
  const allowed = unwrap((setting.json_schema ?? undefined) as JsonSchema | undefined)?.enum;
  const offered = offeredChannels(current, allowed);
  const report = useChannelReport(current);
  const [asking, setAsking] = useState(false);
  const [saved, setSaved] = useState<Channel | null>(null);
  const choose = (next: Channel) => {
    // Never send a value the row did not offer, whatever reached the handler.
    if (!offered.includes(next) || next === current || save.isPending || fromEnv) return;
    if (next === "edge") {
      setAsking(true);
      return;
    }
    commit(next);
  };
  const commit = (next: Channel) => {
    setAsking(false);
    setSaved(null);
    save.mutate({ key: CHANNEL_KEY, value: next }, { onSuccess: () => setSaved(next) });
  };
  const segments: Segment<Channel>[] = offered.map((value) => ({
    value,
    label: channelName(value),
    icon: ICONS[value],
  }));
  const edgeLine = edgeToday(report.data);
  const stays = staysLine(current, report.data);
  return (
    <li className="border-b border-border/70 py-4 last:border-b-0" data-setting={CHANNEL_KEY}>
      <div className="flex flex-wrap items-start gap-x-6 gap-y-2 max-sm:flex-col">
        <div className="min-w-0 flex-[1_1_16rem] max-sm:flex-auto">
          <p id={titleId} className="text-ui">
            {t("channel.title")}
          </p>
          <p className="mt-0.5 text-sm text-muted-foreground">{t("channel.stableWhat")}</p>
          <p className="mt-0.5 text-sm text-muted-foreground">{t("channel.edgeWhat")}</p>
          {edgeLine && <p className="mt-1 text-sm">{edgeLine}</p>}
          {stays && <p className="mt-1 text-sm">{stays}</p>}
          {current === "edge" && <p className="mt-1 text-sm">{t("channel.edgeUpdates")}</p>}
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
          role="alertdialog"
          aria-label={t("channel.confirmTitle")}
          className="mt-3 space-y-2 rounded-xl border border-border p-3"
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.stopPropagation();
              setAsking(false);
            }
          }}
        >
          <p className="text-ui">{t("channel.confirmTitle")}</p>
          {/* What Edge is and takes today stands just above; the question says what changes for updating. */}
          <p>{t("channel.confirmWhat")}</p>
          <p>{t("channel.edgeUpdates")}</p>
          <PaneActions align="end" words="all">
            <PaneAction key="cancel" icon={X} autoFocus onClick={() => setAsking(false)}>
              {t("channel.cancel")}
            </PaneAction>
            <PaneAction key="confirm" icon={Check} primary disabled={save.isPending} onClick={() => commit("edge")}>
              {t("channel.confirm")}
            </PaneAction>
          </PaneActions>
        </div>
      )}
    </li>
  );
}
