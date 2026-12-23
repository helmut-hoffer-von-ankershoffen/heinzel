// What a phone's bottom bar has room for. It is counted in the button's real size, which grows with the reader's text,
// on a screen that page zoom makes narrower. The countdown to the meeting and More are never given up: the entries a
// person opens most go first, then Search, Notifications and Today move into the drawer, and Pause stays longest.
import { useSyncExternalStore } from "react";
import { usePlayToggle } from "@/sound/SoundControls";

/** Under this width a page needs the whole screen: no rail beside it, the navigation in the bottom bar. */
export const PHONE_WIDTH = 480;
/** A thumb's target, and the bar's button at the usual text size. */
const TARGET = 44;
/** The countdown and More with the bar's edges, in buttons: two of 36 px, 4 px at each end and the gaps between. */
const STATUS = 84 / TARGET;
/** The same with some air, for as long as entries still find room beside it. */
const ROOMY = 96 / TARGET;
/** At most this many entries, however wide the bar. */
const ENTRIES = 4;

export type PhoneBar = { sound: boolean; today: boolean; notifications: boolean; search: boolean; entries: number };

/** What stands in the bar on a screen this wide, with buttons this wide; `sound`: something can be played or paused. */
export function fitBar(width: number, sound: boolean, button = TARGET): PhoneBar {
  const fits = Math.floor((width - STATUS * button) / button) - 1; // the menu button is always there
  const kept = [...(sound ? ["sound"] : []), "today", "notifications", "search"];
  const shown = new Set(kept.slice(0, Math.max(0, fits)));
  const over = Math.floor((width - ROOMY * button) / button) - 1 - kept.length;
  return {
    sound: shown.has("sound"),
    today: shown.has("today"),
    notifications: shown.has("notifications"),
    search: shown.has("search"),
    entries: shown.size === kept.length ? Math.max(0, Math.min(ENTRIES, over)) : 0,
  };
}

/** Whether the top bar's four buttons would leave its title nothing; then the calendar is under its More too. */
export const tightTop = (width: number, button: number) => width < 4 * button + 60;

let measured = TARGET;
const listeners = new Set<() => void>();
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/** The bar's own menu button says how wide a button is now; nothing measured (no layout) keeps the last. */
export function noteButton(width: number): void {
  if (!(width > 0) || Math.abs(width - measured) < 0.5) return;
  measured = width;
  for (const listener of listeners) listener();
}
export const useBarButton = (): number => useSyncExternalStore(subscribe, () => measured);

/** The bar and the drawer ask the same rule, so what one leaves out the other has. */
export function usePhoneBar(width: number): PhoneBar {
  const button = useBarButton();
  return fitBar(width, usePlayToggle() !== null, button);
}
