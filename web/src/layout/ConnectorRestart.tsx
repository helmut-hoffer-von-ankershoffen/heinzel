// A connector joins or leaves what it serves (mail, calendar) only when hz starts: until then the settings say one
// thing and the running hz does another. One sentence and the restart, so nobody waits for mail that can't come yet.
import { useQueryClient } from "@tanstack/react-query";
import type { SchemaSettingInfo } from "@/api/client";
import { useCapabilities } from "@/api/queries";
import { RestartAndApply } from "@/features/runtime/lifecycle/RestartAndApply";
import { t } from "@/i18n";
import { usePendingSettings } from "./pendingSettings";
import { BINDINGS } from "./settingsSections";

export function ConnectorRestart({
  title,
  serves,
  settings,
  workspace = t("settings.scope.workspace"),
}: Readonly<{
  title: string;
  /** What its adapters serve, such as `imap:mail`. */
  serves: string[];
  settings: SchemaSettingInfo[];
  workspace?: string;
}>) {
  const running = useCapabilities().data?.capabilities ?? [];
  const waits = serves.some((each) => {
    const [adapter = "", capability = ""] = each.split(":");
    const now = running.find(({ name }) => name === capability);
    const chosen = settings.find(({ section, key }) => section === BINDINGS && key === capability.replaceAll("-", "_"));
    if (!now || !chosen || chosen.source === "default") return false; // hz chooses by itself: nothing was decided
    const serving = now.adapters?.length ? now.adapters : [now.bound];
    return [chosen.value].flat().includes(adapter) !== serving.includes(adapter);
  });
  return waits ? <Restart title={title} workspace={workspace} /> : null;
}

function Restart({ title, workspace }: Readonly<{ title: string; workspace: string }>) {
  const client = useQueryClient();
  const { changes } = usePendingSettings();
  return (
    <div className="mt-3 space-y-2">
      <hr className="mb-3 border-border" />
      <p role="status">{t("connectors.restart")}</p>
      {changes.length === 0 && (
        <RestartAndApply changes={[title]} direct bare onApplied={() => client.invalidateQueries()} />
      )}
      {changes.length > 0 && (
        <p className="text-muted-foreground">{t("settings.pending.connectorTarget", { workspace })}</p>
      )}
    </div>
  );
}
