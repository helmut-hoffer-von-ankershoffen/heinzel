// Where the stream's mini-player lives: docked in the left sidebar's column, or floating over the content. Whether it
// is docked and where it floats are remembered per viewer in this browser (storage may be unavailable, which is fine).
// Both sidebar widths offer a dock slot. The collapsed rail keeps the stream mounted while its compact controls
// replace the full card; expanding restores the card without restarting playback.
// The phone app's navigation is a drawer. Docking there is a choice of its own (`phone`): it starts docked, so the player
// is attached from the first pick, and only a viewer's own detach (stored with `phoneChosen`) keeps it floating. A card
// saved before the choice existed was never a choice, so it follows the default. Docked, the card is hidden while the
// drawer is closed.
import { useSyncExternalStore } from "react";

const KEY = "hz.sound.player";

export type DockPref = { docked: boolean; phone: boolean; x: number | null; y: number | null; width: number | null };
const DEFAULT: DockPref = { docked: true, phone: true, x: null, y: null, width: null };

function load(): DockPref {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "null") as Partial<DockPref> | null;
    if (!raw) return DEFAULT;
    const coordinate = (value: unknown) => (typeof value === "number" && Number.isFinite(value) ? value : null);
    const width = coordinate(raw.width);
    return {
      docked: raw.docked !== false,
      phone: (raw as { phoneChosen?: unknown }).phoneChosen === true ? raw.phone !== false : true,
      x: coordinate(raw.x),
      y: coordinate(raw.y),
      width: width && width > 0 ? width : null,
    };
  } catch {
    return DEFAULT;
  }
}

let phoneChosen = false;
let pref = load();
phoneChosen = ((): boolean => {
  try {
    return (JSON.parse(localStorage.getItem(KEY) ?? "null") as { phoneChosen?: unknown } | null)?.phoneChosen === true;
  } catch {
    return false;
  }
})();
let slot: HTMLElement | null = null;
let drawerSlot: HTMLElement | null = null;
let cards = 0;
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
    localStorage.setItem(KEY, JSON.stringify({ ...next, phoneChosen }));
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
export const setFloating = (x: number, y: number): void =>
  save({ docked: false, phone: false, x, y, width: floatingWidth() });

/** Dock into, or take out of, the phone drawer; where a floating card was stays remembered. */
export const setPhoneDocked = (phone: boolean): void => {
  phoneChosen = true;
  save({ ...pref, phone });
};

/** Asks the shell to open or close its phone drawer. */
export const DRAWER_EVENT = "heinzel-player-drawer";
export const showDrawer = (open: boolean): void => {
  window.dispatchEvent(new CustomEvent(DRAWER_EVENT, { detail: open }));
};

/** A mounted player card; the result unmounts it. */
export function mountCard(): () => void {
  cards += 1;
  return () => {
    cards -= 1;
  };
}
/** Whether the phone drawer has a player to show, so it must not make the page's body (the card) inert. */
export const drawerHostsPlayer = (): boolean => pref.phone && cards > 0;

/** A mounted YouTube card requests room only while docked. */
export function setYoutubeCard(active: boolean): void {
  if (youtubeCard === active) return;
  youtubeCard = active;
  emit();
}
export const useYoutubeDock = (): boolean => useSyncExternalStore(subscribe, () => youtubeCard && pref.docked);
export const useYoutubeDrawer = (): boolean => useSyncExternalStore(subscribe, () => youtubeCard && pref.phone);

/** The sidebar's slot, handed over by a ref; the rail marks its slot as compact. */
export function registerSlot(element: HTMLElement | null): void {
  if (slot === element) return;
  slot = element;
  emit();
}
export const useDockSlot = (): HTMLElement | null => useSyncExternalStore(subscribe, () => slot);

/** The open phone drawer's slot. */
export function registerDrawerSlot(element: HTMLElement | null): void {
  if (drawerSlot === element) return;
  drawerSlot = element;
  emit();
}
export const useDrawerSlot = (): HTMLElement | null => useSyncExternalStore(subscribe, () => drawerSlot);

/** For tests: forget the remembered choice and the slot. */
export function resetDock(): void {
  pref = DEFAULT;
  phoneChosen = false;
  slot = null;
  drawerSlot = null;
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
