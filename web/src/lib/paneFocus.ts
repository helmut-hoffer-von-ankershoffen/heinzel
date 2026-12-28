// What a pane, a menu and a dialog do with the focus, in one place. Opened, it takes the focus, so Tab and a screen
// reader go on inside it. Escape closes the one opened last, wherever the focus is. Closed, the focus goes back to the
// button that opened it. Each used to listen for Escape inside itself and heard nothing while the focus was elsewhere:
// after a click in WebKit, which focuses no button, and after a click on plain text in every browser.
import { type RefObject, useEffect, useInsertionEffect, useRef } from "react";
import { flushSync } from "react-dom";

const CONTROL =
  'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), summary, [tabindex]:not([tabindex="-1"])';

/** Whether the person used the keyboard last. Then a pane that opens shows where the focus is; else it stays quiet. */
let keyed = false;
window.addEventListener("keydown", () => (keyed = true), true);
window.addEventListener("pointerdown", () => (keyed = false), true);

/** No frame (`index.css`) round the button that hz itself focused as the pane opened; the first key brings it. */
function quiet(pane: HTMLElement): void {
  const focused = document.activeElement;
  if (keyed || !(focused instanceof HTMLElement) || !pane.contains(focused)) return;
  if (focused.matches("input, select, textarea, [contenteditable]")) return; // the frame says that typing goes there
  focused.dataset.focusQuiet = "";
  const end = () => {
    delete focused.dataset.focusQuiet;
    focused.removeEventListener("blur", end);
    window.removeEventListener("keydown", end, true);
  };
  focused.addEventListener("blur", end);
  window.addEventListener("keydown", end, true);
}

type Options = {
  open: boolean;
  /** On screen. One that is still being measured is hidden, and nothing hidden can take the focus. */
  shown?: boolean;
  pane: RefObject<HTMLElement | null>;
  /** The button that opens it, or a box around that button. Without one: what had the focus when it opened. */
  opener?: RefObject<HTMLElement | null>;
  /** Escape. It may also ask first, or refuse while something runs. */
  onClose: () => void;
  /** Its first control (a menu), the pane itself, whose name a screen reader then says, or none: a preview. */
  into?: "first" | "pane" | "none";
  /** Below everything else that is open, whenever that opened: Escape reaches it last. */
  last?: boolean;
};

type Layer = {
  pane: RefObject<HTMLElement | null>;
  close: () => void;
  openers: () => (HTMLElement | null)[];
  /** What in it had the focus last. A preview in which nothing had it has none to give back. */
  held: Element | null;
};

/** Everything open now, the last one on top. */
const layers: Layer[] = [];

/** A native modal dialog closes itself on Escape. What it covers must not take the key from it. */
const covered = (pane: HTMLElement | null) =>
  [...document.querySelectorAll("dialog:modal")].some((dialog) => !dialog.contains(pane));

/** A form in a tab that is not open, or in a view that is closed and kept for its words, hears no key. */
const onScreen = ({ pane: { current } }: Layer) => Boolean(current?.isConnected && !current.closest("[hidden]"));

let escaping = false;

function onKeyDown(event: KeyboardEvent) {
  // A field that keeps Escape for itself (it brings the old value back) has already said so.
  // A held key repeats: it closes the layer on top once, not the one under it as well.
  if (event.key !== "Escape" || event.defaultPrevented || event.isComposing || event.repeat) return;
  const top = layers.findLast(onScreen);
  if (!top || covered(top.pane.current)) return;
  event.preventDefault();
  escaping = true;
  try {
    flushSync(top.close);
  } finally {
    escaping = false;
  }
}

const inside = (layer: Layer, target: EventTarget | null): Element | null =>
  target instanceof Element && layer.pane.current?.contains(target) ? target : null;
const onFocusIn = (event: FocusEvent) => {
  for (const layer of layers) layer.held = inside(layer, event.target);
};

/** A press is on its way: what it lands on decides about the focus. */
let pressing = false;
const onPress = (event: Event) => {
  pressing = event.type.endsWith("down");
};
const PRESS = ["pointerdown", "mousedown", "pointerup", "mouseup", "pointercancel"] as const;

function add(layer: Layer, last: boolean) {
  if (!layers.length) {
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("focusin", onFocusIn);
    for (const type of PRESS) window.addEventListener(type, onPress, true);
  }
  layer.held = inside(layer, document.activeElement);
  if (last) layers.unshift(layer);
  else layers.push(layer);
}

function remove(layer: Layer) {
  layers.splice(layers.indexOf(layer), 1);
  if (layers.length) return;
  window.removeEventListener("keydown", onKeyDown);
  window.removeEventListener("focusin", onFocusIn);
  for (const type of PRESS) window.removeEventListener(type, onPress, true);
  pressing = false;
}

type Before = { focused: HTMLElement | null; around?: Layer };

/** Who has the focus, and the pane it is in: a menu is gone once its entry has opened a dialog. */
function focusNow(): Before {
  const active = document.activeElement;
  const focused = active instanceof HTMLElement && active !== document.body ? active : null;
  return { focused, around: layers.findLast((layer) => (focused ? inside(layer, focused) : layer.held)) };
}

/** Where the focus came from, best first. The pane around it if that is still open, else the button of that pane. */
function cameFrom({ focused, around }: Before): (HTMLElement | null)[] {
  if (!around) return [focused];
  return [focused, ...(layers.includes(around) ? [around.pane.current] : around.openers())];
}

/** While the focus goes back to a button. One that shows its pane on focus must not open it again then. */
let returning = false;
export const focusReturns = () => returning;

/** Whether the focus is in something open. A page that has only just loaded leaves it there. */
export const focusInPane = () => layers.some((layer) => inside(layer, document.activeElement) !== null);

/** The focus of one pane, menu or dialog, from opening to closing. */
export function usePaneFocus(options: Options): void {
  const { open, shown = open, pane, into = "pane", last = false } = options;
  const latest = useRef(options);
  latest.current = options;
  const before = useRef<Before>({ focused: null });
  // Read before anything in the pane takes the focus as it appears.
  useInsertionEffect(() => {
    if (open) before.current = focusNow();
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const element = pane.current;
    const layer: Layer = {
      pane,
      held: null,
      close: () => latest.current.onClose(),
      openers: () => {
        const box = latest.current.opener?.current;
        const button = box?.matches(CONTROL) ? box : box?.querySelector<HTMLElement>(CONTROL);
        return button ? [button] : cameFrom(before.current);
      },
    };
    add(layer, last);
    return () => {
      // A press beside a pane moves on, to what it lands on; one beside a dialog only closes it.
      const movedOn = !escaping && pressing && element?.getAttribute("aria-modal") !== "true";
      // What had the focus has left the pane and lives on (a footer item back in its place): it sees to the focus itself.
      const moved = !escaping && layer.held?.isConnected;
      remove(layer);
      if (!element || element.isConnected || !layer.held || movedOn || moved) return;
      const page = element.ownerDocument;
      const giveBack = () => {
        // Only a focus that went with the pane. Whoever moved on, to a field or the next dialog, keeps it.
        if (page.activeElement && page.activeElement !== page.body) return;
        returning = true;
        for (const opener of layer.openers()) {
          opener?.focus({ preventScroll: true });
          if (opener !== null && page.activeElement === opener) break;
        }
        returning = false;
      };
      // Anything but Escape: after the event that closed it. While a field is taking the focus, nobody has it.
      if (escaping) giveBack();
      else setTimeout(giveBack);
    };
  }, [open, pane, last]);
  useEffect(() => {
    const element = pane.current;
    if (!open || !shown || into === "none" || !element) return;
    if (!element.contains(document.activeElement)) {
      const first = into === "first" ? element.querySelector<HTMLElement>(CONTROL) : null;
      // A box takes the focus only once it may.
      if (!first && !element.hasAttribute("tabindex")) element.tabIndex = -1;
      (first ?? element).focus({ preventScroll: true });
    }
    quiet(element);
  }, [open, shown, into, pane]);
}
