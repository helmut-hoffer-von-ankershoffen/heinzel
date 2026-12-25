/** The left column's width: remembered per browser profile, in px; every measure is a size of the text (rem). */
const DEFAULT_REM = 16;
/** Down to here the account row at its foot still shows a short name whole. */
const MIN_REM = 14.5;
const MAX_REM = 30;
/** The least the page keeps beside the column where the chat stands below it, as beside the right sidebar. */
const PAGE_MIN = 360;
/** A docked player's 356 px frame (YouTube's least height at 16:9) and the column's border. */
export const PLAYER_WIDTH = 357;
const KEY = "hz.nav.width";

export type NavigationWidth = { width: number; min: number; max: number; initial: number };

/**
 * The width it shows and its bounds. `room` is the window without the audio rail; `beside` is what the page and the
 * chat need to stand side by side: where they do, pulling the column never pushes the chat below the page.
 */
export function navigationWidth(
  wanted: number | null,
  {
    rem,
    room,
    beside,
    player,
    fixedRow,
  }: {
    rem: number;
    room: number;
    beside: number;
    /** A player is docked in the column. */
    player: boolean;
    /** The column's top row holds the window's own buttons too (the Mac app): it needs the whole first width. */
    fixedRow: boolean;
  },
): NavigationWidth {
  const initial = Math.max(DEFAULT_REM * rem, player ? PLAYER_WIDTH : 0);
  const min = player || fixedRow ? initial : MIN_REM * rem;
  const rest = room - DEFAULT_REM * rem >= beside ? beside : PAGE_MIN;
  const max = Math.max(initial, Math.floor(Math.min(MAX_REM * rem, room * 0.4, room - rest)));
  const width = Math.round(Math.min(Math.max(wanted ?? initial, min), max));
  return { width, min, max, initial };
}

export function readNavigationWidth(): number | null {
  try {
    const saved = Number.parseFloat(localStorage.getItem(KEY) ?? "");
    if (Number.isFinite(saved) && saved > 0) return saved;
  } catch {
    // No storage: the default.
  }
  return null;
}

export function writeNavigationWidth(width: number): void {
  try {
    localStorage.setItem(KEY, String(Math.round(width)));
  } catch {
    // Not remembered.
  }
}
