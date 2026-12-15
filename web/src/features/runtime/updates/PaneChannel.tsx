// The Updates pane's channel line (bead 51mra): which channel updates follow, in plain words, and what Edge takes
// today, with the row's own action to the choice in Settings → Updates (a `data-row-actions` ghost icon, so the pane's
// action row and its lead's words stay as they are). Drawn only while the pane is open, so a closed pane asks the
// server nothing.
import { Settings2 } from "lucide-react";
import { useInRouterContext } from "react-router";
import { PaneAction } from "@/components/PaneActions";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { t } from "@/i18n";
import { channelName, edgeToday, useChannelReport } from "./channel";

export function PaneChannel({ channel }: { channel: string | null }) {
  const report = useChannelReport(channel, channel !== null);
  const routed = useInRouterContext();
  if (channel === null) return null;
  const edgeLine = edgeToday(report.data);
  return (
    <div data-pane-channel="" className="flex items-start justify-between gap-2">
      <div className="min-w-0">
        <p>{t("channel.pane", { channel: channelName(channel) })}</p>
        {edgeLine && <p className="text-xs text-muted-foreground">{edgeLine}</p>}
      </div>
      {routed && <ChangeChannel />}
    </div>
  );
}

/** The row's own action: Settings → Updates, where the channel is chosen (only where the app's router is). */
function ChangeChannel() {
  return (
    <div data-row-actions="" className="shrink-0">
      <PaneAction ghost icon={Settings2} to={useSettingsTarget("updates")}>
        {t("channel.change")}
      </PaneAction>
    </div>
  );
}
