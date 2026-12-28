// Where the chat stands and whether its side panel is open. The shell knows the room, the chat's head has the buttons,
// the panel closes itself: one small store, so none of them hands it down through the others.
import {
  type CSSProperties,
  createContext,
  type RefObject,
  useCallback,
  useContext,
  useLayoutEffect,
  useRef,
  useSyncExternalStore,
} from "react";

export type ChatPlace = {
  /** The chat has the whole screen (a phone, an upright iPad): one press leads back to the page. */
  back?: () => void;
  /**
   * Where the side panel stands. `left` of the chat, and the page gets narrower; in the place of the `page`, where that
   * would be too narrow or a finger wants the room; `right` of a chat that has the whole screen; else a `sheet` from
   * below. Never on the answers it is about, as long as there is room beside them.
   */
  panel: "left" | "page" | "right" | "sheet";
  /** As wide as it stands there, in pixels. */
  width: number;
};
export const ChatPlaceContext = createContext<ChatPlace>({ panel: "sheet", width: 0 });

/** As wide as the panel stands beside a page or a chat, in pixels. */
export const INSIDE = 288;
/** The least the chat keeps beside it. */
export const CHAT_LEAST = 320;

const KEY = "hz.chat.inside";
/** The least width of a window in which the page, the panel and the chat usually fit beside each other. */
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
/** Whether a chat shows its side panel now; the shell makes room for it. */
export const useInsideShown = (): boolean => useSyncExternalStore(subscribe, () => chats > 0 && isOpen());

export type InsideControl = {
  open: boolean;
  button: RefObject<HTMLButtonElement | null>;
  toggle: () => void;
  close: () => void;
  /** What the chat leaves free for a panel that stands beside it. */
  room: CSSProperties | undefined;
};

/** The one button and the one panel of this chat. */
export function useInside(): InsideControl {
  const button = useRef<HTMLButtonElement>(null);
  const { panel, width } = useContext(ChatPlaceContext);
  const shown = useSyncExternalStore(subscribe, isOpen);
  const close = useCallback(() => setInside(false), []);
  useLayoutEffect(() => {
    chats += 1;
    changed();
    return () => {
      chats -= 1;
      changed();
    };
  }, []);
  return {
    open: shown,
    button,
    close,
    toggle: () => setInside(!shown),
    room:
      !shown || panel === "sheet" ? undefined : panel === "right" ? { paddingRight: width } : { paddingLeft: width },
  };
}
