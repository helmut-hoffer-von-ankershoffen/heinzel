// Where the stream's mini-player lives: docked in the left sidebar's column, or floating over the content. Whether it
// is docked and where it floats are remembered per viewer in this browser (storage may be unavailable, which is fine).
// Both sidebar widths offer a dock slot. The collapsed rail keeps the stream mounted while its compact controls
// replace the full card; expanding restores the card without restarting playback.
import { useSyncExternalStore } from "react";

const KEY = "hz.sound.player";

export type DockPref = { docked: boolean; x: number | null; y: number | null; width: number | null };
const DEFAULT: DockPref = { docked: true, x: null, y: null, width: null };

function load(): DockPref {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "null") as Partial<DockPref> | null;
    if (!raw) return DEFAULT;
    const coordinate = (value: unknown) => (typeof value === "number" && Number.isFinite(value) ? value : null);
    const width = coordinate(raw.width);
    return {
      docked: raw.docked !== false,
      x: coordinate(raw.x),
      y: coordinate(raw.y),
      width: width && width > 0 ? width : null,
    };
  } catch {
    return DEFAULT;
  }
}

let pref = load();
let slot: HTMLElement | null = null;
let youtubeCard = false;
const listeners = new Set<() => void>();
const emit = () => {
  for (const listener of listeners) listener();
};
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

function save(next: DockPref): void {
  pref = next;
  try {
    localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    // Not remembered; it still holds for this tab.
  }
  emit();
}

/** The remembered choice: docked or floating, and where it floats. */
export const useDockPref = (): DockPref => useSyncExternalStore(subscribe, () => pref);
function floatingWidth(): number | null {
  // Read before notifying the sidebar: detaching a YouTube card can immediately narrow its slot.
  const measured = pref.docked ? slot?.getBoundingClientRect().width : undefined;
  return measured && measured > 0 ? measured : pref.width;
}
export const setDocked = (docked: boolean): void =>
  save({ ...pref, docked, width: docked ? pref.width : floatingWidth() });
export function setFloatingWidth(width: number): void {
  if ((!pref.docked || !slot || slot.hidden) && Number.isFinite(width) && width > 0 && width !== pref.width)
    save({ ...pref, width });
}
/** Float at `x`, `y` (the card's left and top, in the window's pixels). */
export const setFloating = (x: number, y: number): void => save({ docked: false, x, y, width: floatingWidth() });

/** A mounted YouTube card requests room only while docked. */
export function setYoutubeCard(active: boolean): void {
  if (youtubeCard === active) return;
  youtubeCard = active;
  emit();
}
export const useYoutubeDock = (): boolean => useSyncExternalStore(subscribe, () => youtubeCard && pref.docked);

/** The sidebar's slot, handed over by a ref; the rail marks its slot as compact. */
export function registerSlot(element: HTMLElement | null): void {
  if (slot === element) return;
  slot = element;
  emit();
}
export const useDockSlot = (): HTMLElement | null => useSyncExternalStore(subscribe, () => slot);

/** For tests: forget the remembered choice and the slot. */
export function resetDock(): void {
  pref = DEFAULT;
  slot = null;
  youtubeCard = false;
  try {
    localStorage.removeItem(KEY);
  } catch {
    // nothing stored
  }
  emit();
}

/** Within this many pixels of the dock spot, letting go docks the player. */
export const SNAP_PX = 80;
export const nearSlot = (x: number, y: number, rect: { left: number; top: number }): boolean =>
  Math.abs(x - rect.left) <= SNAP_PX && Math.abs(y - rect.top) <= SNAP_PX;
