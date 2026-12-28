// Which answer's context stands open, in which chat: an answer says it, the chat draws the window (ADR 0242).
import { type RefObject, useSyncExternalStore } from "react";

export type Asked = {
  sessionId: string;
  turnId: string;
  /** When that answer came. */
  at: string;
  opener: RefObject<HTMLElement | null>;
};

let asked: Asked | null = null;
const listeners = new Set<() => void>();

export function showHad(next: Asked | null): void {
  asked = next;
  for (const listener of listeners) listener();
}
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};
export const useHad = (sessionId: string): Asked | null => {
  const now = useSyncExternalStore(subscribe, () => asked);
  return now?.sessionId === sessionId ? now : null;
};
