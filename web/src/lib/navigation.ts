/** A panel-only destination opens in the current page, preserving its filters and anchor. */
export function contributionPath(path: string, location: { pathname: string; search: string; hash: string }): string {
  if (!path.startsWith("/?") || path.includes("#")) return path;
  const target = new URLSearchParams(path.slice(2));
  const panel = target.get("panel");
  if (!panel || target.size !== 1) return path;
  const query = new URLSearchParams(location.search);
  query.set("panel", panel);
  return `${location.pathname}?${query}${location.hash}`;
}

/** Query panel destinations are active only when that panel is selected. Other links keep route matching. */
export function contributionPanel(path: string): string | null {
  if (!path.startsWith("/?") || path.includes("#")) return null;
  const target = new URLSearchParams(path.slice(2));
  const panel = target.get("panel");
  return panel && target.size === 1 ? panel : null;
}

export function contributionIsActive(
  path: string,
  location: { pathname: string; search: string; hash: string },
  routeIsActive: boolean,
): boolean {
  const panel = contributionPanel(path);
  if (panel) return new URLSearchParams(location.search).get("panel") === panel;

  const destination = new URL(path, "https://navigation.invalid");
  if (!destination.search) return routeIsActive;
  const current = new URLSearchParams(location.search);
  return routeIsActive && [...destination.searchParams].every(([key, value]) => current.getAll(key).includes(value));
}

type Owned = { module?: string; plugin?: string | null };

/**
 * The entry that stands for the plugin whose page is on screen, though it leads to another of its pages: the only one,
 * or of several the one whose path is nearest above. None where that says nothing: a wrong mark is worse than none.
 */
export function leadingEntry(
  entries: readonly (Owned & { id: string; path: string })[],
  pages: readonly (Owned & { slot: string; route: string | null })[],
  pathname: string,
): string | null {
  const page = pages.find((view) => view.slot === "page" && view.route === pathname);
  if (!page?.module) return null;
  const leading = entries.filter((entry) => contributionPanel(entry.path) === null);
  const same = leading.filter((entry) => entry.module === page.module);
  const own = same.length ? same : leading.filter((entry) => page.plugin && entry.plugin === page.plugin);
  if (own.length === 1) return own[0]?.id ?? null;
  const above = own
    .map((entry) => ({ id: entry.id, to: new URL(entry.path, "https://navigation.invalid").pathname }))
    .filter(({ to }) => pathname === to || pathname.startsWith(`${to}/`))
    .sort((left, right) => right.to.length - left.to.length);
  return above[0] && above[0].to !== above[1]?.to ? above[0].id : null;
}
