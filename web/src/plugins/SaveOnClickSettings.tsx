// A plugin's page in Settings says which of its actions save on click and turns that off (ADR 0186): the person keeps
// the last word over every write that skips the dialog.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { t } from "@/i18n";
import { Switch } from "@/layout/SettingControls";

export function SaveOnClickSettings({ plugin, title }: { plugin: string | null | undefined; title: string }) {
  const queries = useQueryClient();
  const heading = useId();
  const listed = useQuery({
    queryKey: keys.ui.savesOnClick,
    queryFn: () => unwrap(api.GET("/system/ui/saves-on-click")),
    retry: false,
    enabled: Boolean(plugin),
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mine = (listed.data ?? []).find((entry) => entry.plugin === plugin);
  if (!plugin || !mine) return null;
  const toggle = async () => {
    setBusy(true);
    setError(null);
    try {
      await unwrap(api.POST("/system/ui/save-on-click", { body: { plugin, state: mine.on ? "off" : "on" } }));
      await queries.invalidateQueries({ queryKey: keys.ui.all });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section aria-labelledby={heading} className="mt-6" data-testid="save-on-click">
      <div className="flex items-center gap-4">
        <span className="min-w-0 flex-1">
          <h4 id={heading} className="text-ui font-medium">
            {t("save.title")}
          </h4>
          <span className="block text-sm text-muted-foreground">{t("save.help")}</span>
        </span>
        <span className="sr-only" id={`${heading}-switch`}>
          {t("save.switch", { plugin: title })}
        </span>
        <Switch labelledBy={`${heading}-switch`} on={mine.on} disabled={busy} onToggle={() => void toggle()} />
      </div>
      <ul className="mt-2">
        {mine.actions.map((action) => (
          <li
            key={action.id}
            className="flex flex-wrap items-baseline gap-x-4 border-b border-border/70 py-2 text-ui last:border-b-0"
          >
            <span className="min-w-0 flex-1">{action.title}</span>
            <span className="text-sm text-muted-foreground">
              {action.saves ? t("save.saves") : mine.on ? t("save.asksOnce") : t("save.asks")}
            </span>
          </li>
        ))}
      </ul>
      {error && (
        <p role="alert" className="mt-1 text-sm text-bad">
          {error}
        </p>
      )}
    </section>
  );
}
