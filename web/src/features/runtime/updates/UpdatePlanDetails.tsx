// What the update button would change, shown in the pane's details from the same plan the button names (the plan of
// `hz system update --preview`): first what changes (name, from → to), then one collapsed line for the plugins that
// are already newest, one sentence for those that only move from git to their release, and each plugin that stays for
// a reason a person can act on. Never a paragraph per plugin.
import { useId } from "react";
import type { SchemaPluginPlan, SchemaUpdatePlan } from "@/api/client";
import { PluginKeep } from "@/features/runtime/updates/PluginKeep";
import { type MessageKey, t } from "@/i18n";
import { Switch } from "@/layout/SettingControls";
import { type Target, target as targetOf } from "./updateTarget";

/** A plugin that stays or is asked again: its name and what happens to it, in the words of the command line's plan. */
function pluginLine(plugin: SchemaPluginPlan): string {
  const installed = plugin.installed ?? t("updates.plan.unknownVersion");
  return t(`updates.plan.${plugin.action}` as MessageKey, { name: plugin.distribution, installed });
}

export function UpdatePlanDetails({
  plan,
  target = targetOf(plan),
  desktop,
  onDesktop,
  onChoice,
}: Readonly<{
  plan: SchemaUpdatePlan;
  /** What the button installs, worked out from `plan`: the list here and the button say the same. */
  target?: Target;
  desktop: boolean;
  onDesktop: (on: boolean) => void;
  /** A plugin was kept or let go: the plan has to be read again. */
  onChoice?: () => void;
}>) {
  const labelId = useId();
  const named =
    target.core !== null || target.build !== null || target.plugins.length > 0 || target.refreshed.length > 0;
  const others = [...target.staying, ...target.current.filter((plugin) => plugin.remembered)];
  const names = target.migrating.map((plugin) => plugin.distribution).join(", ");
  return (
    <div className="mt-2 space-y-2 text-sm">
      {/* The server's own line says why nothing newer is known; on main it stands with the build below. */}
      {!plan.latest && (
        <p className="whitespace-pre-line break-words">
          {(!target.build && plan.core) || t("updates.plan.core.unknown", { current: plan.current })}
        </p>
      )}
      {named ? (
        <div>
          <p className="text-xs text-muted-foreground">{t("updates.plan.changes")}</p>
          <ul aria-label={t("updates.plan.changes")} className="space-y-1">
            {/* On main the plan's own line says what happens to hz: no version names that build. */}
            {target.build && plan.core && <li className="break-words">{plan.core}</li>}
            {target.core && (
              <li>
                <span>{t("updates.plan.core.update", { current: plan.current, latest: target.core })}</span>
                {target.unchecked && (
                  <span className="block text-xs text-muted-foreground">{t("updates.plan.core.unchecked")}</span>
                )}
              </li>
            )}
            {target.plugins.map((plugin) => (
              <li key={plugin.name} className="break-words">
                <span>
                  {t("updates.plan.update", {
                    name: plugin.name,
                    installed: plugin.from ?? t("updates.plan.unknownVersion"),
                    target: plugin.to,
                  })}
                </span>
                {/* A pin that moves with the update is said before the click, not found out after it. */}
                {plugin.detail && <span className="block text-xs text-muted-foreground">{plugin.detail}</span>}
              </li>
            ))}
            {target.refreshed.map((plugin) => (
              <li key={plugin.distribution} className="break-words">
                {pluginLine(plugin)}
              </li>
            ))}
          </ul>
        </div>
      ) : (
        plan.latest &&
        target.migrating.length === 0 && (
          // Newer than the channel's newest release, or something newer was left out (the line above the button names it):
          // the plan's own line says why hz stays.
          <p>{plan.core && (plan.latest !== plan.current || plan.left_out) ? plan.core : t("updates.plan.nothing")}</p>
        )
      )}
      {target.current.length > 0 && (
        <details>
          <summary className="cursor-pointer pointer-coarse:py-3">
            {target.current.length === 1
              ? t("updates.plan.currentOne")
              : t("updates.plan.currentMany", { count: target.current.length })}
          </summary>
          <ul aria-label={t("updates.plan.currentList")} className="mt-1 text-xs text-muted-foreground">
            {target.current.map((plugin) => (
              <li key={plugin.distribution} className="break-words">
                {pluginLine(plugin)}
              </li>
            ))}
          </ul>
        </details>
      )}
      {target.migrating.length > 0 && (
        <p className="break-words text-xs text-muted-foreground">
          {target.migrating.length === 1
            ? t("updates.plan.migrateOne", { names })
            : t("updates.plan.migrateMany", { count: target.migrating.length, names })}
          {". "}
          {t("updates.plan.migrateHow")}
        </p>
      )}
      {others.length > 0 && (
        <ul aria-label={t("updates.plan.plugins")} className="space-y-1">
          {others.map((plugin) => (
            <li key={plugin.distribution} className="break-words">
              <span className={plugin.action === "unreadable" ? "text-bad" : undefined}>{pluginLine(plugin)}</span>
              {plugin.detail && <span className="block text-xs text-muted-foreground">{plugin.detail}</span>}
              {(plugin.action === "unreadable" || plugin.remembered) && (
                <PluginKeep name={plugin.distribution} undo={plugin.remembered === true} onChanged={onChoice} />
              )}
            </li>
          ))}
        </ul>
      )}
      {plan.desktop && (
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <p id={labelId}>{t("updates.plan.desktop")}</p>
            <p className="text-xs text-muted-foreground">{t("updates.plan.desktopHelp")}</p>
          </div>
          <Switch labelledBy={labelId} on={desktop} disabled={false} onToggle={() => onDesktop(!desktop)} />
        </div>
      )}
    </div>
  );
}
