// The theme as this browser last showed it, kept whole (`hz.theme.last`): the next start draws in it at once instead of
// waiting for hz's list, and changes only what hz then answers differently. The splash's own few colours are kept apart
// (web/src/splash/snapshot.ts), because index.html reads them before the app is there.
// The start never depends on it: what cannot be drawn is thrown away once, and the page starts as on a first visit.
import type { SchemaThemeView } from "@/api/client";
import { backdropCss, coloursOf, type Signals } from "./variants";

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
  if (theme.fonts !== undefined && !(Array.isArray(theme.fonts) && theme.fonts.every(isRecord))) return false;
  try {
    for (const dark of [false, true]) backdropCss(coloursOf(theme as SchemaThemeView, dark, kept.signals).backdrop);
    return true;
  } catch {
    return false;
  }
}

/** Whether hz has named the theme to this page: until then it draws in the kept one. */
let answered = false;

/** The theme kept last time, or null: a first start, storage that is off, or what the app cannot draw, now gone. */
export function readKeptTheme(): KeptTheme | null {
  try {
    const stored = window.localStorage.getItem(KEPT_THEME_KEY);
    if (stored === null) return null;
    const kept = parsed(stored);
    if (drawable(kept)) return kept;
    window.localStorage.removeItem(KEPT_THEME_KEY);
  } catch {
    // Storage is off: a first start each time.
  }
  return null;
}

function parsed(stored: string): unknown {
  try {
    return JSON.parse(stored);
  } catch {
    return null;
  }
}

/**
 * The whole page broke. If it still drew in a kept theme, that goes and the page starts once more, as on a first visit;
 * any other fault stays on the error screen.
 */
export function startWithoutKeptTheme(reload = () => window.location.reload()): void {
  if (answered || readKeptTheme() === null) return;
  keepTheme(undefined);
  if (readKeptTheme() === null) reload(); // still there: the next start would break the same way, and the one after it
}

/** Keep `kept`, as hz named it, for the next start; undefined forgets it. Never throws: it is a convenience. */
export function keepTheme(kept: KeptTheme | undefined): void {
  answered = true;
  try {
    if (kept) window.localStorage.setItem(KEPT_THEME_KEY, JSON.stringify(kept));
    else window.localStorage.removeItem(KEPT_THEME_KEY);
  } catch {
    // Full or blocked: the next start waits for hz's list.
  }
}
