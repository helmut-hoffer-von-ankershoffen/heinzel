// Where "Inside NAME" stands (ADR 0242): small at the right of the chat, or large in the page's place. It is one view
// and never on the screen twice: while the large one is shown, the small one is not drawn. The shell knows the room,
// the chat's head, its pictures and the gauge have the presses, the view closes itself: one small store, so none of
// them hands it down through the others.
import {
  type CSSProperties,
  createContext,
  type ReactNode,
  type RefObject,
  useCallback,
  useContext,
  useLayoutEffect,
  useMemo,
  useRef,
  useSyncExternalStore,
} from "react";
import { useThere } from "@/api/there";
import { type InsideTab, openBeside, type Part, useBeside } from "./parts";

export type ChatPlace = {
  /** The chat has the whole screen (a phone, an upright iPad): one press leads back to the page. */
  back?: () => void;
  navigation?: ReactNode;
  /** Where the small view stands: at the `right` of the chat, or where the two don't fit a `sheet` from below. */
  panel: "right" | "sheet";
  /** As wide as it stands there, in pixels. */
  width: number;
  /** The Heinzel whose large view is on the screen now. */
  large: string | null;
};
export const ChatPlaceContext = createContext<ChatPlace>({ panel: "sheet", width: 0, large: null });

/** As wide as the small view, in pixels: its four words fit, and it is as wide as the least page. */
export const INSIDE = 360;
/** The least the chat keeps beside it. */
export const CHAT_LEAST = 320;

const KEY = "hz.chat.inside";
/** The least width of a window in which the page, the chat and the small view usually fit beside each other. */
const WIDE = 1440;
/** Beside the page it stays from one visit to the next; elsewhere it is only there while somebody looks. */
function kept(): boolean {
  try {
    return window.innerWidth >= WIDE && localStorage.getItem(KEY) === "true";
  } catch {
    return false; // no storage: closed at first
  }
}

let open: boolean | null = null;
/** The chats with a Heinzel on the screen: the first start has none, and nothing to look into. */
let chats = 0;
/** What opened it last, which gets the focus back. */
let pressed: HTMLElement | null = null;
const listeners = new Set<() => void>();
const changed = () => {
  for (const listener of listeners) listener();
};
const isOpen = () => {
  open ??= kept();
  return open;
};

export function setInside(next: boolean): void {
  if (next === isOpen()) return;
  open = next;
  try {
    localStorage.setItem(KEY, String(next));
  } catch {
    // Not remembered.
  }
  changed();
}
/** Once the large view has gone: back to what opened it, if nothing else has the focus by then. */
export function focusOpener(): void {
  requestAnimationFrame(() => {
    if (document.activeElement === document.body && pressed?.isConnected) pressed.focus({ preventScroll: true });
  });
}
/** Forget it, for a test that begins anew. */
export function forgetInside(): void {
  open = null;
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
/** Whether the small view is open and a chat is there to stand beside; the shell makes room for it. */
export const useInsideShown = (): boolean => useSyncExternalStore(subscribe, () => chats > 0 && isOpen());

/** How the large view is moved: another tab in its address, or away from it. Set by the host while one is there. */
type Large = { go: (tab: InsideTab, part?: Part) => void; leave: () => void };
let largeOne: Large | null = null;
export function setLarge(next: Large | null): void {
  largeOne = next;
}

export type InsideControl = {
  /** It is on the screen, small or large. */
  open: boolean;
  /** "Look inside". */
  button: RefObject<HTMLButtonElement | null>;
  /** The Heinzel's picture in the chat's head, the one that the keyboard reaches. */
  picture: RefObject<HTMLButtonElement | null>;
  /** What gets the focus back once the small one is closed. */
  opener: RefObject<HTMLElement | null>;
  toggle: () => void;
  close: () => void;
  /** Open a tab at one part of it; pressed again while that is in sight, the small view closes. */
  go: (tab: InsideTab, part: Part, from?: HTMLElement | null) => void;
  /** The small one is drawn. */
  small: boolean;
  /** What the chat leaves free for the small view beside it. */
  room: CSSProperties | undefined;
};

/** Whether the heading of a part is to be seen in the small view now. */
function inSight(part: Part): boolean {
  const heading = document.querySelector<HTMLElement>(`[data-inside-view] [data-part="${part}"]`);
  const box = heading?.closest<HTMLElement>("[data-inside-scroll]");
  if (!heading || !box) return false;
  const [at, around] = [heading.getBoundingClientRect(), box.getBoundingClientRect()];
  return at.bottom >= around.top && at.top <= around.bottom;
}

/** The presses of one chat that lead inside its Heinzel. */
export function useInside(sessionId = ""): InsideControl {
  const button = useRef<HTMLButtonElement>(null);
  const picture = useRef<HTMLButtonElement>(null);
  const { panel, width, large } = useContext(ChatPlaceContext);
  const shown = useSyncExternalStore(subscribe, isOpen);
  const isLarge = large !== null && large === sessionId;
  /** On another computer: one looks inside where it lives (ADR 0243), and the view waits for one that lives here. */
  const elsewhere = useThere(sessionId) !== undefined;
  const small = shown && large === null && !elsewhere;
  const tab = useBeside();
  const close = useCallback(() => setInside(false), []);
  useLayoutEffect(() => {
    if (elsewhere) return;
    chats += 1;
    changed();
    return () => {
      chats -= 1;
      changed();
    };
  }, [elsewhere]);
  const opener = useMemo<RefObject<HTMLElement | null>>(
    () => ({
      get current() {
        return pressed?.isConnected ? pressed : button.current;
      },
      set current(next) {
        pressed = next;
      },
    }),
    [],
  );
  const press = (to: InsideTab, part: Part, from?: HTMLElement | null) => {
    if (elsewhere) return;
    pressed = from ?? picture.current;
    if (isLarge) return largeOne?.go(to, part);
    // Of the picture the whole tab is what it opens; the gauge leads to one part among others.
    if (small && tab === to && (to === "customize" || inSight(part))) return setInside(false);
    openBeside(to, part);
    setInside(true);
  };
  // The same function for good: a message that is long read is not drawn again for it.
  const latest = useRef(press);
  latest.current = press;
  const go = useCallback((to: InsideTab, part: Part, from?: HTMLElement | null) => latest.current(to, part, from), []);
  return {
    open: small || isLarge,
    button,
    picture,
    opener,
    close,
    small,
    toggle: () => {
      pressed = button.current;
      if (isLarge) largeOne?.leave();
      else setInside(!shown);
    },
    go,
    room: small && panel === "right" ? { paddingRight: width } : undefined,
  };
}
