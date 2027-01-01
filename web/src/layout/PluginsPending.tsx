import { useIsMutating, useQueryClient } from "@tanstack/react-query";
import { CircleStop, RefreshCw, RotateCw } from "lucide-react";
import { pluginChangeKey, usePluginsPending } from "@/api/queries";
import { FooterItem } from "@/components/FooterItem";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { useWorkspaces } from "@/workspaces/workspaces";
import { usePendingSettings } from "./pendingSettings";
import {
  activatePlugins,
  pluginInstallReceiptExists,
  stopPluginActivation,
  usePluginActivation,
} from "./pluginActivation";
import { PendingSettingNames } from "./SettingsRestartBar";

/**
 * Installed plugins differ from what this server loaded, however they changed (`hz system plugin add` in a terminal,
 * another window): the footer and Settings list the changes and offer Restart and apply.
 * The control only appears while something is pending.
 */
export function PluginsPending({
  inline = false,
  reload = () => window.location.reload(),
}: {
  inline?: boolean;
  reload?: () => void;
}) {
  const pending = usePluginsPending();
  const activation = usePluginActivation();
  const client = useQueryClient();
  const changing = useIsMutating({ mutationKey: pluginChangeKey }) > 0;
  const waiting = usePendingSettings();
  const staged = waiting.changes.length > 0;
  const changes = pending.data?.changes ?? [];
  // Settings kept for later wait here too, outside Settings, also after the page was loaded again (a restart by hz's own
  // update): it says so and offers Restart and apply, which writes them first.
  const kept = inline ? 0 : waiting.changes.length;
  const workspace =
    useWorkspaces({ follow: false, enabled: kept > 0 }).data?.name?.trim() || t("settings.scope.workspace");
  // In Settings the bottom bar is then the one banner: it names the plugins too and restarts once for both.
  if (inline && staged && !activation.pending && !activation.observation && !activation.blocked && !activation.error)
    return null;
  if (changes.length === 0 && kept === 0 && !activation.pending && !activation.observation && !activation.blocked)
    return null;
  const receipt = pluginInstallReceiptExists();
  const busy = receipt || changing || activation.changing;
  const start = () => {
    void activatePlugins(
      reload,
      () => !pluginInstallReceiptExists() && !client.isMutating({ mutationKey: pluginChangeKey }),
    );
  };
  const lines = changes.map((change) =>
    t(`pluginsPending.${change.change}`, { name: change.distribution, version: change.version ?? "" }),
  );
  const themes = changes.flatMap((change) => change.themes ?? []);
  const ready = !activation.blocked && !busy && !activation.observation && !activation.pending;
  const only = kept > 0 && changes.length === 0;
  const waitingLabel = t(kept === 1 ? "settings.pending.waiting.one" : "settings.pending.waiting.many", {
    count: kept,
  });
  const details = (
    <>
      {kept > 0 && (
        <>
          <p>{t("settings.pending.waitingDetail", { workspace })}</p>
          <PendingSettingNames changes={waiting.changes} />
        </>
      )}
      {changes.length > 0 && <p>{t("pluginsPending.intro")}</p>}
      <ul className="list-inside list-disc">
        {lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      {themes.map((theme) => (
        <p key={theme} className="text-xs text-muted-foreground">
          {t("pluginsPending.theme", { theme })}
        </p>
      ))}
      {busy && !activation.pending && !activation.observation && (
        <p className="text-muted-foreground">{t("pluginsPending.finishChange")}</p>
      )}
      {activation.phase && !activation.error && (
        <p role="status">{t(activation.phase === "applied" ? "lifecycle.phase.applied" : "lifecycle.restarting")}</p>
      )}
      {activation.error && (
        <p role="alert" className="text-bad">
          {activation.error}
        </p>
      )}
    </>
  );
  const actions = (
    <>
      {ready && !activation.changing && (
        <PaneAction icon={RotateCw} primary onClick={start}>
          {t("lifecycle.action")}
        </PaneAction>
      )}
      {activation.error && activation.observation && !activation.pending && !activation.changing && (
        <PaneAction icon={RefreshCw} onClick={start}>
          {t("lifecycle.checkAgain")}
        </PaneAction>
      )}
      {activation.pending && (activation.phase === "reconnecting" || activation.phase === "verifying") && (
        <PaneAction icon={CircleStop} onClick={stopPluginActivation}>
          {t("lifecycle.stopChecking")}
        </PaneAction>
      )}
    </>
  );
  if (inline) {
    return (
      <section className="mb-4 space-y-2 rounded-xl border border-warn/50 bg-warn/5 p-3 text-sm">
        <h3 className="font-medium">{t("pluginsPending.restartRequired")}</h3>
        {details}
        <PaneActions className="px-0" align="end" words="all">
          {actions}
        </PaneActions>
      </section>
    );
  }
  return (
    <FooterItem
      label={only ? waitingLabel : t("pluginsPending.title")}
      state="warn"
      icon={RotateCw}
      className="animate-pulse text-warn"
      actions={actions}
      actionRow={{ align: "end", words: "all" }}
    >
      <div className="space-y-2 px-1.5 pb-1.5">{details}</div>
    </FooterItem>
  );
}
