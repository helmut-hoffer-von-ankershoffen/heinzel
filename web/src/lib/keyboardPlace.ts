import { writtenField } from "./viewport";

/** Where the scrolled page stands. */
interface Place {
  top: number;
  /** The same, measured from the top of the panel, when that is in view. */
  fromPanel: number | null;
  /** Scrolled to the panel, or as far towards it as there is something to scroll. */
  atPanel: boolean;
}

/** A page moved by a finger or the wheel has come to rest once nothing has moved it for so long. */
const REST_MS = 200;

/**
 * Put the page back where it stood once the keyboard on the screen is gone.
 *
 * The page above the panel fills the room (`min-h-full`). With a keyboard open the room is smaller, so the page is
 * shorter, the browser cuts the scroll position to what is left, and the field is brought into view. When the room
 * comes back the page grows again, but the position stays: the chat then stood 21 points too low on a phone in
 * landscape, and upright its message field was out of sight.
 *
 * So the place counts as it was when the room got smaller while somebody writes. A later scroll in a room at rest is
 * the person's own, or a link's, and is the new place. Scrolled to the panel means so in any room, also after a turn.
 * While a finger or the wheel moves the page, or it still runs on after that, it is left alone in any room.
 * `below`: the page and the panel under it, where both are in this box.
 */
export function keepPlace(box: HTMLElement, below?: { page: HTMLElement; panel: HTMLElement }): () => void {
  const panel = below?.panel;
  const read = (): Place => {
    const top = box.scrollTop;
    const height = box.clientHeight;
    if (!panel || top <= 0 || panel.offsetTop >= top + height) return { top, fromPanel: null, atPanel: false };
    const end = Math.min(panel.offsetTop, box.scrollHeight - height);
    return { top, fromPanel: top - panel.offsetTop, atPanel: Math.abs(top - end) <= 1 };
  };
  let place = read();
  let room = { width: box.clientWidth, height: box.clientHeight };
  /** The room before the keyboard took its part, until it is back, and whether the field is one of the panel's. */
  let before: { width: number; height: number; inPanel: boolean } | null = null;
  // The browser's own cut, and the field's way into view, arrive with the frames right after a change of the window or
  // of the room, which may follow the window a frame later.
  let settling = 0;
  const settle = () => {
    cancelAnimationFrame(settling);
    settling = requestAnimationFrame(() => {
      settling = requestAnimationFrame(() => {
        settling = 0;
      });
    });
  };
  // A drag in the chat's own list reaches this box too, but does not move it: only its own scroll says that.
  let touched = Number.NEGATIVE_INFINITY;
  let moved = Number.NEGATIVE_INFINITY;
  let written = -1;
  const recent = (time: number) => performance.now() - time < REST_MS;
  const touch = () => {
    touched = performance.now();
  };
  // Whoever goes into a field is done with scrolling: what follows is the keyboard's.
  const focused = () => {
    touched = moved = Number.NEGATIVE_INFINITY;
  };
  const changed = () => box.clientWidth !== room.width || box.clientHeight !== room.height;
  const scrolled = () => {
    // The field's own way into view as the keyboard comes: nobody's scroll, whatever a finger touched just before.
    if (changed() || (settling && writtenField())) return;
    if (box.scrollTop !== written && (recent(touched) || recent(moved))) moved = performance.now();
    if (recent(moved) || !settling) place = read();
  };
  const resized = () => {
    if (!changed()) {
      if (!before || (room.width === before.width && room.height >= before.height)) place = read();
      return;
    }
    const field = writtenField();
    if (field && !before) before = { ...room, inPanel: panel?.contains(field) ?? false };
    const grew = box.clientWidth === room.width && box.clientHeight > room.height;
    room = { width: box.clientWidth, height: box.clientHeight };
    settle();
    const turned = before !== null && room.width !== before.width;
    // With the keyboard open the field decides what is in view. An iPad's key to hide it leaves the focus in the field,
    // and after a turn nobody knows how much room there is without it: then more room than before says it.
    if (field && before && (turned ? !grew : room.height < before.height)) return;
    // Turned, the old position means nothing: show the panel written in, if the room holds all of it.
    const show = turned
      ? (place.atPanel || before?.inPanel) && panel && panel.offsetHeight <= room.height
      : place.atPanel;
    if (recent(moved)) place = read();
    else if (panel && show) box.scrollTop = panel.offsetTop;
    else if (before && !turned)
      box.scrollTop = panel && place.fromPanel !== null ? panel.offsetTop + place.fromPanel : place.top;
    written = box.scrollTop;
    // The room of the iPhone app comes back in two steps, and in landscape the bars leave theirs before the keyboard
    // takes it: the place holds from the first step to the last.
    if (before && !turned && (field || room.height < before.height)) return;
    before = null;
    place = read();
  };
  const observer = new ResizeObserver(resized);
  observer.observe(box);
  if (below) observer.observe(below.page);
  box.addEventListener("scroll", scrolled, { passive: true });
  box.addEventListener("touchmove", touch, { passive: true });
  box.addEventListener("wheel", touch, { passive: true });
  box.addEventListener("focusin", focused);
  window.addEventListener("resize", settle);
  window.visualViewport?.addEventListener("resize", settle);
  return () => {
    observer.disconnect();
    cancelAnimationFrame(settling);
    box.removeEventListener("scroll", scrolled);
    box.removeEventListener("touchmove", touch);
    box.removeEventListener("wheel", touch);
    box.removeEventListener("focusin", focused);
    window.removeEventListener("resize", settle);
    window.visualViewport?.removeEventListener("resize", settle);
  };
}
