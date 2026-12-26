// The Updates pane's channel line (bead 51mra): which channel updates follow, in plain words, what Beta and
// Dev take today, and that a version newer than the channel stays; with the row's own action to the choice in
// Settings → Updates (`data-row-actions`, so the pane's action row and its lead's words stay as they are). Drawn only
// while the pane is open, so a closed pane asks the server nothing.
import { Settings2 } from "lucide-react";
import { useInRouterContext, useNavigate } from "react-router";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { channelName, channelsToday, leftOutLines, staysLine, useChannelReport } from "./channel";

export function PaneChannel({
  channel,
  leftOut,
}: {
  channel: string | null;
  /** What the plan under the button left out; undefined while there is no plan, then the channel's own answer counts. */
  leftOut?: string | null;
}) {
  const report = useChannelReport(channel, channel !== null);
  const routed = useInRouterContext();
  if (channel === null) return null;
  const stays = staysLine(channel, report.data);
  return (
    <div data-pane-channel="">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p>{t("channel.pane", { channel: channelName(channel) })}</p>
          {stays && <p className="text-muted-foreground">{stays}</p>}
          {channelsToday(report.data).map((line) => (
            <p key={line} className="text-xs text-muted-foreground">
              {line}
            </p>
          ))}
        </div>
        {routed && <ChangeChannel />}
      </div>
      {leftOutLines(leftOut === undefined ? report.data?.left_out : leftOut).map((line) => (
        <p key={line} className="mt-1 break-words">
          {line}
        </p>
      ))}
    </div>
  );
}

/** The row's own action, with its word: Settings → Updates, where the channel is chosen (only inside the router). */
function ChangeChannel() {
  const navigate = useNavigate();
  const settings = useSettingsTarget("updates");
  return (
    <div data-row-actions="" className="shrink-0">
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="pointer-coarse:h-11"
        aria-label={t("channel.changeName")}
        onClick={() => navigate(settings)}
      >
        <Settings2 aria-hidden />
        {t("channel.change")}
      </Button>
    </div>
  );
}
