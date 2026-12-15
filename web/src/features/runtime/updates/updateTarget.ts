// What a click on the pane's update button installs, read from ONE source: the plan the server previewed
// (`hz system update --preview`). The button's label, the line above it, the details' list and the install request
// (the plan's `token`) all come from this one plan, so the version a person reads is the version that installs. The
// server installs exactly the plan the token names, or nothing (it answers with the new plan).

import type { SchemaPluginPlan, SchemaUpdatePlan } from "@/api/client";
import { t } from "@/i18n";
import type { AutoUpdateStatus } from "./autoUpdateApi";

export type Change = { name: string; from: string | null; to: string };

export type Target = {
  /** The Heinzel version the click installs; null when hz itself stays. */
  core: string | null;
  /** Each plugin that gets a newer version. */
  plugins: Change[];
  /** Plugins that are asked again (they follow a branch or a range): they may change, no version is known. */
  refreshed: SchemaPluginPlan[];
  /** Plugins that keep their version but move from git to their release: said once, never per plugin. */
  migrating: SchemaPluginPlan[];
  /** Plugins already newest, the migrating ones included. */
  current: SchemaPluginPlan[];
  /** Plugins that stay as they are for a reason a person may want to read: kept, skipped, unreadable. */
  staying: SchemaPluginPlan[];
  /** Whether the click would change anything at all. */
  changes: boolean;
  /**
   * The version that automatic updates do not install yet, because it has not passed its safety checks (no
   * acceptance yet, or still inside its waiting time). A click installs it only after a confirmation naming it.
   */
  unchecked: string | null;
  /** The button's words: they name the exact target. */
  label: string;
  /** The line above the button: everything the click installs, and that it restarts. */
  line: string;
  /** The plan's name, sent with the install so the server installs exactly this or nothing. */
  token: string;
};

const coreTarget = (plan: SchemaUpdatePlan): string | null =>
  plan.latest && plan.latest !== plan.current ? plan.latest : null;

/** "Heinzelmännchen 0.9.94 and heinzel-sm 0.4.5", or a count once more than one plugin moves. */
function what(core: string | null, plugins: Change[]): string {
  const first = plugins[0];
  const pluginWords =
    plugins.length === 0 || !first
      ? null
      : plugins.length === 1
        ? t("updates.target.plugin", { name: first.name, version: first.to })
        : t("updates.count.many", { count: plugins.length });
  const coreWords = core ? t("updates.target.core", { version: core }) : null;
  if (coreWords && pluginWords) return t("updates.target.and", { first: coreWords, second: pluginWords });
  return coreWords ?? pluginWords ?? "";
}

/**
 * The target of a click, from the previewed plan. `auto` is the server's automatic-update plan: when automatic
 * updates are on and looked at hz, a newest release they would not install themselves is not safety-checked yet.
 */
export function target(plan: SchemaUpdatePlan, auto?: AutoUpdateStatus, edge = false): Target {
  const all = plan.plugins ?? [];
  const core = coreTarget(plan);
  const plugins = all
    .filter((plugin) => plugin.action === "update" && plugin.target)
    .map((plugin) => ({ name: plugin.distribution, from: plugin.installed ?? null, to: plugin.target as string }));
  const refreshed = all.filter((plugin) => plugin.action === "refresh");
  const current = all.filter((plugin) => plugin.action === "current");
  const migrating = current.filter((plugin) => Boolean(plugin.moves_to));
  const staying = all.filter((plugin) => plugin.action === "kept" || plugin.action === "unreadable");
  const named = core !== null || plugins.length > 0;
  const changes = named || refreshed.length > 0 || migrating.length > 0;
  const checkedByAuto = auto?.enabled === true && auto.core_checked === true && !edge;
  const unchecked = core !== null && checkedByAuto && auto.core !== core ? core : null;
  const label = core
    ? t(unchecked ? "updates.action.toUnchecked" : "updates.action.to", { version: core })
    : plugins.length === 1
      ? t("updates.action.pluginOne")
      : plugins.length > 1
        ? t("updates.action.pluginMany", { count: plugins.length })
        : changes
          ? t("updates.manualAction")
          : t("updates.action.none");
  const line = named
    ? t("updates.target.installs", { what: what(core, plugins) })
    : changes
      ? t("updates.target.asksAgain")
      : t("updates.target.nothing");
  return {
    core,
    plugins,
    refreshed,
    migrating,
    current,
    staying,
    changes,
    unchecked,
    label,
    line,
    token: plan.token ?? "",
  };
}
