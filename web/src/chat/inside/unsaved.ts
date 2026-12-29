// What somebody typed inside a Heinzel and has not saved yet. A form says that it holds such words; as long as one does,
// the host keeps that Heinzel's view as it stands, also while it is closed or another one's is shown, and the view keeps
// the tab the form is in. So neither Escape nor the cross, a press beside it, another tab or another chat costs a word:
// opened again, the form is there as it was left. Nor does an update reload the page by itself meanwhile.
import { createContext, useContext, useEffect, useSyncExternalStore } from "react";
import { registerReloadHold } from "@/features/runtime/updates/work";
import type { InsideTab } from "./parts";

/** Whose view a form stands in; null outside of one, where nothing is kept. */
export const ViewOf = createContext<string | null>(null);
/** The tab a form stands in. */
export const TabOf = createContext<InsideTab | null>(null);

type Form = { sessionId: string; tab: InsideTab | null };
const forms = new Set<Form>();
let held: readonly string[] = [];
const listeners = new Set<() => void>();
const changed = () => {
  const now = new Set([...forms].map(({ sessionId }) => sessionId));
  if (held.length !== now.size || !held.every((one) => now.has(one))) held = [...now];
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
  const tab = useContext(TabOf);
  useEffect(() => {
    if (!typed) return;
    return registerReloadHold(() => "words");
  }, [typed]);
  useEffect(() => {
    if (!typed || sessionId === null) return;
    const form = { sessionId, tab };
    forms.add(form);
    changed();
    return () => {
      forms.delete(form);
      changed();
    };
  }, [typed, sessionId, tab]);
}

/** It is deleted for good, and what was typed in its view with it: nothing keeps that view, or the page, any more. */
export function dropUnsaved(sessionId: string): void {
  for (const form of forms) if (form.sessionId === sessionId) forms.delete(form);
  changed();
}

/** The Heinzels in whose view such words stand. */
export const useHeld = (): readonly string[] => useSyncExternalStore(subscribe, () => held);
/** Whether such words stand in this tab of a Heinzel's view. */
export const useTabHeld = (sessionId: string, tab: InsideTab): boolean =>
  useSyncExternalStore(subscribe, () => [...forms].some((form) => form.sessionId === sessionId && form.tab === tab));
