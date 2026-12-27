// A finger takes the panel away the way it came: down on a phone, to the right on an iPad. The panel follows the finger,
// and let go it leaves or springs back. What scrolls in it scrolls first; only at its top does a pull down take the sheet.
import { FIELDS, FLICK, RECENT, SLACK } from "@/lib/grabStrips";

/** Let go after this share of its size, and it leaves. */
const ENOUGH = 0.3;
const GLIDE = 180;

type Pull = { x: number; y: number; by: number; taken: boolean; atTop: boolean; trail: { to: number; at: number }[] };

/** `away` closes `sheet` once it has left towards `side`. Returns what stops it. */
export function pullShut(sheet: HTMLElement, side: "down" | "right", away: () => void): () => void {
  let pull: Pull | null = null;
  let timer = 0;
  const down = side === "down";
  const place = (by: number, glides = false) => {
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    sheet.style.transition = glides && !still ? `transform ${GLIDE}ms ease-out` : "none";
    sheet.style.transform = by ? `translate${down ? "Y" : "X"}(${by}px)` : "";
  };
  const scrolled = (target: EventTarget | null) => {
    for (let node = target instanceof Element ? target : null; node && node !== sheet; node = node.parentElement)
      if (node.scrollTop > 0) return true;
    return false;
  };
  const start = (event: TouchEvent) => {
    const touch = event.touches[0];
    pull = null;
    if (!touch || event.touches.length > 1 || (event.target as Element).closest?.(FIELDS)) return;
    pull = { x: touch.clientX, y: touch.clientY, by: 0, taken: false, atTop: !scrolled(event.target), trail: [] };
  };
  const move = (event: TouchEvent) => {
    const touch = event.touches[0];
    if (!pull || !touch) return;
    const [across, along] = [touch.clientX - pull.x, touch.clientY - pull.y];
    const [with_, against] = down ? [along, across] : [across, along];
    if (!pull.taken) {
      if (Math.max(Math.abs(across), Math.abs(along)) < SLACK) return;
      if (with_ <= Math.abs(against) || (down && !pull.atTop)) {
        pull = null; // it scrolls, or goes elsewhere
        return;
      }
      pull.taken = true;
    }
    if (event.cancelable) event.preventDefault();
    pull.by = Math.max(0, with_);
    pull.trail.push({ to: with_, at: event.timeStamp });
    while (pull.trail.length > 2 && event.timeStamp - (pull.trail[1]?.at ?? 0) >= RECENT) pull.trail.shift();
    place(pull.by);
  };
  const end = (event: TouchEvent) => {
    const held = pull;
    pull = null;
    if (!held?.taken) return;
    const [first, last] = [held.trail[0], held.trail.at(-1)];
    const speed = first && last && first !== last ? (last.to - first.to) / Math.max(1, last.at - first.at) : 0;
    const size = down ? sheet.offsetHeight : sheet.offsetWidth;
    const goes = event.type === "touchend" && (speed >= FLICK || held.by >= size * ENOUGH);
    place(goes ? size : 0, true);
    if (goes) timer = window.setTimeout(away, GLIDE);
  };
  sheet.addEventListener("touchstart", start, { passive: true });
  sheet.addEventListener("touchmove", move, { passive: false });
  sheet.addEventListener("touchend", end);
  sheet.addEventListener("touchcancel", end);
  return () => {
    window.clearTimeout(timer);
    sheet.removeEventListener("touchstart", start);
    sheet.removeEventListener("touchmove", move);
    sheet.removeEventListener("touchend", end);
    sheet.removeEventListener("touchcancel", end);
  };
}
