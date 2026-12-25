// A sheet goes back by hand to the edge it came from: it follows the finger or the mouse, and let go it closes, or
// springs back. A press without a pull is still a click, an upward pull still scrolls. The sheet needs
// `touch-action: pan-y`, or the browser takes the finger for itself.
import { FIELDS, FLICK, OWN_PULL, pressNothing, RECENT, SLACK, scrolls, speedOf } from "./grabStrips";

/** Let go after this share of its width, and it closes. */
const ENOUGH = 1 / 3;
/** Milliseconds it takes to glide out or back. */
const GLIDE = 160;

type Pull = { id: number; x: number; y: number; by: number; taken: boolean; trail: { x: number; at: number }[] };

/** Let `sheet`, which came in from the left, be pulled back there; `away` closes it. Returns what stops it. */
export function pullAway(sheet: HTMLElement, away: () => void): () => void {
  let pull: Pull | null = null;
  let gliding: (() => void) | null = null;

  /** Something under the pointer has a pull of its own: a field, a row that scrolls sideways, a thing to be dragged. */
  const taken = (event: PointerEvent) => {
    for (const node of event.composedPath()) {
      if (node === sheet) return false;
      if (
        node instanceof HTMLElement &&
        (node.matches(event.pointerType === "mouse" ? OWN_PULL : FIELDS) || scrolls(node))
      )
        return true;
    }
    return true;
  };
  const place = (shift: string, glides = false) => {
    sheet.style.transition = glides ? `transform ${GLIDE}ms ease-out` : "";
    sheet.style.transform = shift;
  };
  const press = (event: PointerEvent) => {
    gliding?.();
    pull = null;
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || taken(event)) return;
    const { pointerId: id, clientX: x, clientY: y } = event;
    pull = { id, x, y, by: 0, taken: false, trail: [{ x, at: event.timeStamp }] };
  };
  const move = (event: PointerEvent) => {
    if (!pull || event.pointerId !== pull.id) return;
    const across = event.clientX - pull.x;
    if (!pull.taken) {
      const along = Math.abs(event.clientY - pull.y);
      if (Math.max(Math.abs(across), along) < SLACK) return;
      if (Math.abs(across) <= along) {
        pull = null;
        return;
      }
      pull.taken = true;
      sheet.style.userSelect = "none";
      getSelection()?.removeAllRanges();
      sheet.setPointerCapture?.(pull.id);
    }
    const { trail } = pull;
    trail.push({ x: event.clientX, at: event.timeStamp });
    while (trail.length > 2 && event.timeStamp - (trail[1]?.at ?? 0) >= RECENT) trail.shift();
    pull.by = Math.min(0, across);
    place(`translateX(${pull.by}px)`);
  };
  /** Glide to `shift`, then `after`; at once for who wants less motion. */
  const glide = (shift: string, after: () => void) => {
    const done = () => {
      gliding = null;
      clearTimeout(timer);
      after();
      place("");
      sheet.style.userSelect = "";
    };
    gliding = done;
    const timer = setTimeout(done, GLIDE);
    place(shift, true);
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) done();
  };
  const letGo = (event: PointerEvent) => {
    const held = pull;
    if (!held || event.pointerId !== held.id) return;
    pull = null;
    if (!held.taken) return;
    pressNothing();
    const flicked = speedOf(held.trail, event.timeStamp) >= FLICK; // it counts a pull to the left as forward
    const goes = event.type === "pointerup" && (flicked || -held.by >= sheet.offsetWidth * ENOUGH);
    if (goes) glide("translateX(-100%)", away);
    else glide("translateX(0px)", () => undefined);
  };
  // A link, a picture or marked text would be dragged away instead.
  const drag = (event: DragEvent) => {
    if (pull) event.preventDefault();
  };

  sheet.addEventListener("pointerdown", press);
  sheet.addEventListener("pointermove", move);
  sheet.addEventListener("pointerup", letGo);
  sheet.addEventListener("pointercancel", letGo);
  sheet.addEventListener("dragstart", drag);
  return () => {
    gliding?.();
    pull = null;
    place("");
    sheet.style.userSelect = "";
    sheet.removeEventListener("pointerdown", press);
    sheet.removeEventListener("pointermove", move);
    sheet.removeEventListener("pointerup", letGo);
    sheet.removeEventListener("pointercancel", letGo);
    sheet.removeEventListener("dragstart", drag);
  };
}
