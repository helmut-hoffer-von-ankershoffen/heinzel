// The bookmark tree as `hz system bookmark list` gives it: a flat list, depth-first, each entry naming its folder.
import type { SchemaBookmark, SchemaBookmarkList } from "@/api/client";

/** Every entry, depth-first in order; none while the list hasn't arrived. */
export const entries = (list: SchemaBookmarkList | undefined): SchemaBookmark[] => list?.bookmarks ?? [];

/** The bookmarks (not folders) at the top level, in order: what the navigation lists. */
export const topLevel = (list: SchemaBookmarkList | undefined): SchemaBookmark[] =>
  entries(list).filter((entry) => entry.kind === "bookmark" && !entry.parent);

/** The folders, in order, for a "put it in" choice. */
export const folders = (list: SchemaBookmarkList | undefined): SchemaBookmark[] =>
  entries(list).filter((entry) => entry.kind === "folder");

/** The entries of one folder (the top level for null), in order. */
export const siblings = (list: SchemaBookmarkList, parent: string | null): SchemaBookmark[] =>
  entries(list).filter((entry) => (entry.parent ?? null) === parent);

/** The first bookmark with exactly this address, or undefined. */
export const bookmarkOf = (
  list: SchemaBookmarkList | undefined,
  url: string | undefined,
): SchemaBookmark | undefined =>
  url ? entries(list).find((entry) => entry.kind === "bookmark" && entry.url === url) : undefined;

/** `https://host[:port]` of an HTTPS address, as the bookmark list names origins; null for anything else. */
export function originOf(url: string | undefined): string | null {
  try {
    const parsed = new URL(url ?? "");
    return parsed.protocol === "https:" ? parsed.origin : null;
  } catch {
    return null;
  }
}

/** Whether `entry` is `folder` itself or inside it: a folder never moves into its own subtree. */
export function inside(list: SchemaBookmarkList, entry: string, folder: string): boolean {
  const parents = new Map(entries(list).map((item) => [item.id, item.parent ?? null]));
  for (let current: string | null = entry; current; current = parents.get(current) ?? null)
    if (current === folder) return true;
  return false;
}

export type Place = { parent: string | null; before: string | null };

/** Where a dragged entry lands when dropped on `target`: into a folder, else before a bookmark; null if refused. */
export function dropPlace(list: SchemaBookmarkList, dragged: string, target: SchemaBookmark | null): Place | null {
  if (target === null) return { parent: null, before: null };
  if (target.id === dragged) return null;
  if (target.kind === "folder") return inside(list, target.id, dragged) ? null : { parent: target.id, before: null };
  if (target.parent && inside(list, target.parent, dragged)) return null;
  return { parent: target.parent ?? null, before: target.id };
}

/** Where an entry lands one step up or down among its siblings; null at the edge. */
export function stepPlace(list: SchemaBookmarkList, entry: SchemaBookmark, step: -1 | 1): Place | null {
  const row = siblings(list, entry.parent ?? null);
  const index = row.findIndex((item) => item.id === entry.id);
  const target = index + step;
  if (index < 0 || target < 0 || target >= row.length) return null;
  // Down: before the entry after the next one, or last.
  const before = step < 0 ? row[target] : row[target + 1];
  return { parent: entry.parent ?? null, before: before?.id ?? null };
}

/** The list as `move` leaves it, for showing a move before hz has answered; the list itself when it is refused. */
export function movedList(list: SchemaBookmarkList, entry: string, place: Place): SchemaBookmarkList {
  const all = entries(list);
  const start = all.findIndex((item) => item.id === entry);
  const node = all[start];
  if (!node) return list;
  const baseDepth = node.depth ?? 0;
  let end = start + 1;
  while (end < all.length && (all[end]?.depth ?? 0) > baseDepth) end += 1;
  const block = all.slice(start, end);
  if (place.parent && inside(list, place.parent, entry)) return list;
  const rest = [...all.slice(0, start), ...all.slice(end)];
  const parentAt = place.parent ? rest.findIndex((item) => item.id === place.parent) : -1;
  if (place.parent && parentAt < 0) return list;
  const depth = place.parent ? (rest[parentAt]?.depth ?? 0) + 1 : 0;
  let at = rest.length;
  const beforeAt = place.before ? rest.findIndex((item) => item.id === place.before) : -1;
  if (beforeAt >= 0) at = beforeAt;
  else if (place.parent) {
    at = parentAt + 1;
    while (at < rest.length && (rest[at]?.depth ?? 0) > depth - 1) at += 1;
  }
  const shift = depth - baseDepth;
  const placed = block.map((item, index) => ({
    ...item,
    depth: (item.depth ?? 0) + shift,
    ...(index === 0 ? { parent: place.parent } : {}),
  }));
  return { ...list, bookmarks: [...rest.slice(0, at), ...placed, ...rest.slice(at)] };
}

/** What a pointer at `y` means among the same-folder `rows` (top and bottom of each): the place, or null. */
export function reorderPlace(
  list: SchemaBookmarkList,
  dragged: SchemaBookmark,
  rows: readonly { id: string; top: number; bottom: number }[],
  y: number,
): Place | null {
  const row = siblings(list, dragged.parent ?? null);
  const ahead = rows.find((item) => y < (item.top + item.bottom) / 2);
  const before = ahead?.id ?? null;
  // No change: dropped before itself or before the entry that already follows it.
  const index = row.findIndex((item) => item.id === dragged.id);
  const next = row[index + 1]?.id ?? null;
  if (before === dragged.id || before === next) return null;
  return { parent: dragged.parent ?? null, before };
}

/** A typed address as a bookmark's: https:// is assumed, and only an HTTPS address with a dotted host counts. */
export function bookmarkAddress(value: string): string | null {
  const input = value.trim();
  if (!input || /\s/.test(input)) return null;
  const candidate = /^[a-z][a-z\d+.-]*:\/\//i.test(input) ? input : `https://${input}`;
  try {
    const url = new URL(candidate);
    return url.protocol === "https:" && url.hostname.includes(".") && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

/** The entries the navigation's tree shows: everything not inside a closed folder, in order. */
export function shownEntries(list: SchemaBookmarkList | undefined, open: ReadonlySet<string>): SchemaBookmark[] {
  const shown: SchemaBookmark[] = [];
  let closedAt: number | null = null;
  for (const entry of entries(list)) {
    const depth = entry.depth ?? 0;
    if (closedAt !== null && depth > closedAt) continue;
    closedAt = entry.kind === "folder" && !open.has(entry.id) ? depth : null;
    shown.push(entry);
  }
  return shown;
}

export type TreeKey = "ArrowDown" | "ArrowUp" | "ArrowLeft" | "ArrowRight" | "Home" | "End";
export type TreeStep = { focus?: string; open?: string; close?: string };

/** What a key does at `current` in the shown tree, as a tree view does it: move, open or fold. */
export function treeStep(
  shown: readonly SchemaBookmark[],
  open: ReadonlySet<string>,
  current: string,
  key: TreeKey,
): TreeStep {
  const index = shown.findIndex((entry) => entry.id === current);
  const entry = shown[index];
  if (!entry) return {};
  if (key === "Home") return { focus: shown[0]?.id };
  if (key === "End") return { focus: shown.at(-1)?.id };
  if (key === "ArrowDown") return { focus: shown[index + 1]?.id };
  if (key === "ArrowUp") return { focus: shown[index - 1]?.id };
  const folder = entry.kind === "folder";
  if (key === "ArrowRight") {
    if (!folder) return {};
    if (!open.has(entry.id)) return { open: entry.id };
    const child = shown[index + 1];
    return child?.parent === entry.id ? { focus: child.id } : {};
  }
  if (folder && open.has(entry.id)) return { close: entry.id };
  return entry.parent ? { focus: entry.parent } : {};
}
