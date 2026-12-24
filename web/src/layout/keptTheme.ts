// The theme as this browser last showed it, kept whole (`hz.theme.last`): the next start draws in it at once instead of
// waiting for hz's list, and changes only what hz then answers differently. The splash's own few colours are kept apart
// (web/src/splash/snapshot.ts), because index.html reads them before the app is there.
import type { SchemaThemeView } from "@/api/client";
import { coloursOf, type Signals } from "./variants";

export const KEPT_THEME_KEY = "hz.theme.last";

/** The theme, and the time of day and weather its variant followed. */
export type KeptTheme = { theme: SchemaThemeView; signals: Signals };

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** Whether the app can draw in it: another build of the app may have kept it, or half of it. */
function drawable(kept: unknown): kept is KeptTheme {
  if (!isRecord(kept) || !isRecord(kept.theme) || !isRecord(kept.signals)) return false;
  const { theme } = kept;
  if (typeof theme.name !== "string" || !isRecord(theme.light) || !isRecord(theme.dark)) return false;
  if (typeof theme.font_sans !== "string" || typeof theme.font_mono !== "string") return false;
  if (theme.fonts !== undefined && !Array.isArray(theme.fonts)) return false;
  try {
    for (const dark of [false, true]) coloursOf(theme as SchemaThemeView, dark, kept.signals);
    return true;
  } catch {
    return false;
  }
}

/** The theme kept last time, or null: a first start, storage that is off, or something the app cannot draw. */
export function readKeptTheme(): KeptTheme | null {
  try {
    const kept: unknown = JSON.parse(window.localStorage.getItem(KEPT_THEME_KEY) ?? "null");
    return drawable(kept) ? kept : null;
  } catch {
    return null;
  }
}

/** Keep `kept` for the next start; undefined forgets it. Never throws: it is a convenience. */
export function keepTheme(kept: KeptTheme | undefined): void {
  try {
    if (kept) window.localStorage.setItem(KEPT_THEME_KEY, JSON.stringify(kept));
    else window.localStorage.removeItem(KEPT_THEME_KEY);
  } catch {
    // Full or blocked: the next start waits for hz's list.
  }
}
