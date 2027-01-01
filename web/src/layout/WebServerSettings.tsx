import { useQueryClient } from "@tanstack/react-query";
import type { ApplyOptions } from "@/features/runtime/lifecycle/controller";
import { RestartAndApply } from "@/features/runtime/lifecycle/RestartAndApply";
import { t } from "@/i18n";
import { usePendingSettings } from "./pendingSettings";
import { PendingRestartPreview } from "./SettingsRestartBar";

/** Restart only the authenticated server serving this window, and keep its open work mounted. */
export function WebServerSettings({
  options,
  workspace = t("settings.scope.workspace"),
  working = false,
  onWorkingChange,
}: {
  options?: ApplyOptions;
  workspace?: string;
  working?: boolean;
  onWorkingChange?: (working: boolean) => void;
}) {
  const client = useQueryClient();
  const { changes } = usePendingSettings();
  return (
    <section aria-label={t("webServer.title")} className="space-y-4 text-sm">
      <h3 className="text-ui font-medium">{t("webServer.title")}</h3>
      {!working && <p className="text-muted-foreground">{t("webServer.description")}</p>}
      <RestartAndApply
        changes={[t("webServer.disconnect")]}
        actionLabel={t("webServer.restart")}
        confirmation={t("webServer.confirmation")}
        onWorkingChange={onWorkingChange}
        preview={<PendingRestartPreview workspace={workspace} />}
        settings={changes.flatMap((change) => (change.expected ? [change.expected] : []))}
        appliedMessage={t("webServer.reconnected")}
        options={options}
        onApplied={() => client.invalidateQueries()}
      />
    </section>
  );
}
