// The sidebar entries installed plugins declare (ADR 0072), in the open navigation and in the rail of icons, each with
// the number of things that wait behind it when its plugin counts them. The plugin's name decides nothing here.
import type { LucideIcon } from "lucide-react";
import { Link, matchPath, useLocation } from "react-router";
import type { SchemaNavEntry } from "@/api/client";
import { useNavigation, useWaiting } from "@/api/queries";
import { standing } from "@/api/standing";
import { ICONS, useEffectRunner } from "@/components/Contributions";
import { CountBadge, namedCount } from "@/components/CountBadge";
import { type AppIcon, ownIcon } from "@/components/PluginIcon";
import { contributionIsActive, contributionPath, leadingEntry } from "@/lib/navigation";
import { cn } from "@/lib/utils";
import { useViews } from "@/plugins/Views";
import { NAV_LIST, navLink, RAIL_LIST, railLink } from "./navRows";

export type ProviderEntry = {
  id: string;
  title: string;
  icon: AppIcon | LucideIcon;
  effect: NonNullable<SchemaNavEntry["sidebar"]>;
  /** On screen is the page or panel it opens ("page"), or another page of its plugin ("within"). */
  active: "page" | "within" | null;
  /** How many things wait there; 0 when none do or the plugin does not count. */
  count: number;
  /** Its title and what waits, as a screen reader says it. */
  name: string;
};

export function useProviderEntries(): ProviderEntry[] {
  const navigation = useNavigation();
  const location = useLocation();
  const views = useViews();
  const entries = (navigation.data ?? []).filter((entry) => entry.sidebar && !entry.problem);
  const waiting = useWaiting(entries.some((entry) => entry.waiting_label));
  // A number has no room for "as of": one that is not fresh is not shown.
  const counts = new Map((standing(waiting).act ? (waiting.data ?? []) : []).map((item) => [item.id, item.count ?? 0]));
  const paths = entries.flatMap(({ id, module, plugin, sidebar }) =>
    sidebar?.kind === "navigate" ? [{ id, module, plugin, path: sidebar.path }] : [],
  );
  const here = new Set(
    paths
      .filter(({ path }) =>
        contributionIsActive(
          path,
          location,
          matchPath({ path: new URL(path, "https://navigation.invalid").pathname, end: true }, location.pathname) !==
            null,
        ),
      )
      .map(({ id }) => id),
  );
  const leading = leadingEntry(paths, views.data ?? [], location.pathname);
  return entries.flatMap((entry) => {
    const effect = entry.sidebar;
    if (!effect) return [];
    const count = entry.waiting_label ? (counts.get(entry.id) ?? 0) : 0;
    const active = here.has(entry.id) ? "page" : entry.id === leading ? "within" : null;
    return [
      {
        id: entry.id,
        title: entry.title,
        icon: ownIcon(entry.icon_src, ICONS[entry.icon]),
        effect,
        active,
        count,
        name: namedCount(entry.title, count, entry.waiting_label ?? ""),
      },
    ];
  });
}

/** One entry as a link, or as a button when it runs something; `icon` draws the icon alone, with the number on it. */
export function ProviderLink({
  entry,
  icon = false,
  run,
  className,
  badge = "top-0.5 right-0.5",
}: {
  entry: ProviderEntry;
  icon?: boolean;
  run: ReturnType<typeof useEffectRunner>["run"];
  className: ({ isActive }: { isActive: boolean }) => string;
  /** Where the number stands on the icon alone. */
  badge?: string;
}) {
  const location = useLocation();
  const { effect, icon: Icon } = entry;
  const content = icon ? (
    <>
      <Icon aria-hidden />
      <CountBadge count={entry.count} className={cn("absolute", badge)} />
    </>
  ) : (
    <>
      <Icon aria-hidden />
      <span className="min-w-0 flex-1 truncate">{entry.title}</span>
      <CountBadge count={entry.count} className="h-5 min-w-5 px-1.5 text-xs" />
    </>
  );
  const named = {
    title: entry.name,
    "aria-label": icon || entry.count > 0 ? entry.name : undefined,
  };
  return effect.kind === "navigate" ? (
    <Link
      to={contributionPath(effect.path, location)}
      className={cn(className({ isActive: entry.active !== null }), icon && "relative")}
      aria-current={entry.active === "within" ? "true" : (entry.active ?? undefined)}
      {...named}
    >
      {content}
    </Link>
  ) : (
    <button
      type="button"
      className={cn(className({ isActive: false }), icon ? "relative" : "w-full text-left")}
      onClick={() => run(effect)}
      {...named}
    >
      {content}
    </button>
  );
}

export function ProviderNavigation({ compact = false }: { compact?: boolean }) {
  const entries = useProviderEntries();
  const { run, dialog } = useEffectRunner();
  if (!entries.length) return null;
  return (
    <>
      <ul className={cn("mt-5", compact ? RAIL_LIST : NAV_LIST)}>
        {entries.map((entry) => (
          <li key={entry.id}>
            <ProviderLink entry={entry} icon={compact} run={run} className={compact ? railLink : navLink} />
          </li>
        ))}
      </ul>
      {dialog}
    </>
  );
}
