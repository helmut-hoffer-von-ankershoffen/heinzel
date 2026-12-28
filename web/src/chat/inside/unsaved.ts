// What somebody typed inside a Heinzel and has not saved yet. A form says that it holds such words; as long as one does,
// the host keeps that Heinzel's view as it stands, also while it is closed or another one's is shown. So neither Escape
// nor the cross, a press beside it or another chat costs a word: opened again, the form is there as it was left.
import { createContext, useContext, useEffect, useSyncExternalStore } from "react";

/** Whose view a form stands in; null outside of one, where nothing is kept. */
export const ViewOf = createContext<string | null>(null);

const forms = new Map<string, number>();
let held: readonly string[] = [];
const listeners = new Set<() => void>();
const count = (sessionId: string, by: 1 | -1) => {
  const now = (forms.get(sessionId) ?? 0) + by;
  if (now > 0) forms.set(sessionId, now);
  else forms.delete(sessionId);
  if (held.length === forms.size && held.every((one) => forms.has(one))) return;
  held = [...forms.keys()];
  for (const listener of listeners) listener();
};
const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};

/** For a form: `typed` while it holds words that would be lost with it. */
export function useUnsaved(typed: boolean): void {
  const sessionId = useContext(ViewOf);
  useEffect(() => {
    if (!typed || sessionId === null) return;
    count(sessionId, 1);
    return () => count(sessionId, -1);
  }, [typed, sessionId]);
}

/** The Heinzels in whose view such words stand. */
export const useHeld = (): readonly string[] => useSyncExternalStore(subscribe, () => held);
