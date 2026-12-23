// What a click on the pane's update button installs, read from ONE source: the plan the server previewed
// (`hz system update --preview`). The button's label, the line above it, the details' list and the install request
// (the plan's `token`) all come from this one plan, so the version a person reads is the version that installs. The
// server installs exactly the plan the token names, or nothing (it answers with the new plan).

import type { SchemaPluginPlan, SchemaUpdatePlan } from "@/api/client";
import { t } from "@/i18n";
import type { AutoUpdateStatus } from "./autoUpdateApi";

export type Change = {
  name: string;
  from: string | null;
  to: string;
  /** The server's line about this update when it has one: a pin that moves with it is said before the click. */
  detail: string | null;
};

export type Target = {
  /** The Heinzel version the click installs; null when hz itself stays, or follows a channel's newest build. */
  core: string | null;
  /** The channel whose newest build the click installs (`edge`, `main`): no published version names it. */
  build: string | null;
  /** Each plugin that gets a newer version. */
  plugins: Change[];
  /** Plugins that are asked again (they follow a branch or a range): they may change, no version is known. */
  refreshed: SchemaPluginPlan[];
  /** Plugins that keep their version but move from git to their release: said once, never per plugin. */
  migrating: SchemaPluginPlan[];
  /** Plugins already newest that stay exactly as they are (the migrating ones are not counted here). */
  current: SchemaPluginPlan[];
  /** Plugins that stay as they are for a reason a person may want to read: kept, skipped, unreadable. */
  staying: SchemaPluginPlan[];
  /** Whether the click would change anything at all. */
  changes: boolean;
  /**
   * The version that automatic updates looked at and do not install themselves yet: no safety verdict, or still
   * inside its waiting time. A click installs it only after a confirmation naming it.
   */
  unchecked: string | null;
  /** The button's words: they name the exact target. */
  label: string;
  /** The line above the button: everything the click installs, and that it restarts. */
  line: string;
  /** The plan's name, sent with the install so the server installs exactly this or nothing. */
  token: string;
};

/** How the pane offers the click: the way to update, an option beside automatic updates, or a second try. */
export type Mode = "update" | "optional" | "retry";

export type Context = {
  /** The server's automatic-update plan, when it answered. */
  auto?: AutoUpdateStatus;
  /** The channel hz follows; on `edge` and `main` a click installs that channel's newest build. */
  channel?: string | null;
  mode?: Mode;
};

/** The release hz moves to, as the plan says; a plan of an older server has no target, only the newest release. */
const coreTarget = (plan: SchemaUpdatePlan): string | null =>
  plan.target !== undefined ? plan.target : plan.latest && plan.latest !== plan.current ? plan.latest : null;

/** "Heinzelmännchen 0.9.94 and heinzel-sm 0.4.5", or a count once more than one plugin moves. */
function what(core: string | null, plugins: Change[]): string {
  const first = plugins[0];
  const pluginWords =
    plugins.length === 0 || !first
      ? null
      : plugins.length === 1
        ? t("updates.target.plugin", { name: first.name, version: first.to })
        : t("updates.count.many", { count: plugins.length });
  if (core && pluginWords) return t("updates.target.and", { first: core, second: pluginWords });
  return core ?? pluginWords ?? "";
}

/** The channel's name in a sentence: `edge` is what people read as Dev. */
const buildName = (channel: string): string => (channel === "edge" ? t("channel.edge") : channel);

function labelOf(core: string | null, build: string | null, plugins: number, unchecked: boolean, mode: Mode): string {
  if (build) return t("updates.action.build", { channel: buildName(build) });
  if (core && mode === "retry") return t("updates.action.retry", { version: core });
  if (core && mode === "optional")
    return t(unchecked ? "updates.action.nowUnchecked" : "updates.action.now", { version: core });
  if (core) return t(unchecked ? "updates.action.toUnchecked" : "updates.action.to", { version: core });
  if (plugins > 0 && mode === "optional") return t("updates.action.nowPlugins");
  if (plugins === 1) return t("updates.action.pluginOne");
  return plugins > 1 ? t("updates.action.pluginMany", { count: plugins }) : t("updates.manualAction");
}

/**
 * The target of a click, from the previewed plan. Automatic updates install only a release they cleared (`auto.core`):
 * a newest release they looked at and hold back is confirmed by name before it installs. On `edge`
 * and `main` the click installs that channel's newest build, whatever stable release the plan's `latest` names.
 */
export function target(plan: SchemaUpdatePlan, { auto, channel, mode = "update" }: Context = {}): Target {
  const all = plan.plugins ?? [];
  const build = channel === "edge" || channel === "main" ? channel : null;
  const core = build ? null : coreTarget(plan);
  const plugins = all
    .filter((plugin) => plugin.action === "update" && plugin.target)
    .map((plugin) => ({
      name: plugin.distribution,
      from: plugin.installed ?? null,
      to: plugin.target as string,
      detail: plugin.detail?.trim() || null,
    }));
  const refreshed = all.filter((plugin) => plugin.action === "refresh");
  const settled = all.filter((plugin) => plugin.action === "current");
  const migrating = settled.filter((plugin) => Boolean(plugin.moves_to));
  const current = settled.filter((plugin) => !plugin.moves_to);
  const staying = all.filter((plugin) => plugin.action === "kept" || plugin.action === "unreadable");
  const named = core !== null || build !== null || plugins.length > 0;
  const changes = named || refreshed.length > 0 || migrating.length > 0;
  // Asked only where automatic updates looked at hz and would not install this version themselves. Switched off, or
  // before they looked, nobody asked for a verdict and none is claimed.
  const held = auto?.enabled === true && auto.core_checked === true && auto.core !== core;
  const unchecked = core !== null && held ? core : null;
  const label = changes ? labelOf(core, build, plugins.length, unchecked !== null, mode) : t("updates.action.none");
  const words = what(
    build
      ? t("updates.target.build", { channel: buildName(build) })
      : core
        ? t("updates.target.core", { version: core })
        : null,
    plugins,
  );
  const line = named
    ? t(
        mode !== "optional"
          ? "updates.target.installs"
          : build === "edge"
            ? "updates.target.optionalEdge"
            : "updates.target.optional",
        { what: words },
      )
    : changes
      ? t("updates.target.asksAgain")
      : "";
  return {
    core,
    build,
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
